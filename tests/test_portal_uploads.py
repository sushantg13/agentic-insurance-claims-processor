"""The portal's uploads, PDS library and PDS PDFs.

B3.4: a new PDS reaches ingestion from the portal with no code change. The upload link puts it at
the key that starts the PDS bundler, so these tests check the link: its key, its size limit, the
uploader tag, and the refusals (bad product or id, an id already ingested). Claims go the same way to
intake. The PDF is built from the PDS's own Markdown, at the version ingestion recorded.
"""

from datetime import datetime, timezone

import pytest
from conftest import CLAIMS_TABLE, EVIDENCE, INBOX, INTAKE_LOG_TABLE, PDS_TABLE, REGION
from fastapi.testclient import TestClient

from claims_ui.app import create_app
from claims_ui.auth import AuthConfig
from claims_ui.pdf import markdown_to_pdf
from claims_ui.read import Config, NotFound, Reader
from claims_ui.uploads import MAX_PDS_BYTES, Refused, Uploader

SOURCES = "test-pds-sources"
USER = "tester@v2.ai"
NOW = datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc)
# A small stand-in PDS: the real ones are V2's material and stay out of the repository.
PDS_MD = """# Test Home Insurance — Product Disclosure Statement

Effective date 1 July 2027.

| | |
|---|---|
| Claims | 13 00 00 |

## 4. Insured Events

### 4.1 Fire

We cover **loss or damage** caused by fire.

#### 4.1.1 Exclusions

- scorching, unless:
  - a fire also occurs; or
  - the item is a wall.
- arson by *you*.

## 10. Glossary

**Fire** means flames.
"""


@pytest.fixture
def sources(aws):
    aws.s3.create_bucket(Bucket=SOURCES, CreateBucketConfiguration={"LocationConstraint": REGION})
    aws.s3.put_bucket_versioning(Bucket=SOURCES, VersioningConfiguration={"Status": "Enabled"})
    return aws


@pytest.fixture
def uploader(sources):
    return Uploader(sources.s3, sources.pds, SOURCES, INBOX, now=lambda: NOW)


@pytest.fixture
def reader(sources):
    config = Config(claims_table=CLAIMS_TABLE, evidence_bucket=EVIDENCE, knowledge_bucket="unused", pds_table=PDS_TABLE,
                    pds_sources_bucket=SOURCES, inbox_bucket=INBOX, intake_log_table=INTAKE_LOG_TABLE)
    import boto3

    return Reader(config, s3=sources.s3, dynamodb=boto3.resource("dynamodb", region_name=REGION))


# --- PDS upload links ---

def test_b3_4_a_pds_upload_link_targets_the_key_that_starts_ingestion(uploader):
    link = uploader.pds("Home", " CLA-HOME-2027 ", 1234, USER)

    assert link.key == "home/CLA-HOME-2027.md"
    assert link.url.startswith("https://")
    assert link.fields["key"] == "home/CLA-HOME-2027.md"
    assert link.fields["x-amz-meta-uploaded-by"] == USER
    assert link.fields["Content-Type"] == "text/markdown"
    assert "policy" in link.fields  # signed: S3 refuses a post that strays from it


def test_b3_4_motor_pdss_go_to_the_motor_folder(uploader):
    assert uploader.pds("motor", "CLA-MOTOR-2027", 10, USER).key == "motor/CLA-MOTOR-2027.md"


@pytest.mark.parametrize(
    ("product", "pds_id", "size", "why"),
    [
        ("travel", "CLA-TRAVEL-2027", 10, "Home or Motor"),
        ("home", "cla-home-2027", 10, "capital letters"),
        ("home", "CLA-HOME-2027/../X", 10, "capital letters"),
        ("home", "CLA--HOME", 10, "capital letters"),
        ("home", "", 10, "capital letters"),
        ("home", "CLA-HOME-2027", 0, "between"),
        ("home", "CLA-HOME-2027", MAX_PDS_BYTES + 1, "between"),
    ],
)
def test_b3_4_bad_pds_uploads_are_refused_with_a_reason(uploader, product, pds_id, size, why):
    with pytest.raises(Refused, match=why):
        uploader.pds(product, pds_id, size, USER)


@pytest.mark.parametrize(("status", "why"), [("READY", "already ingested"), ("BUNDLED", "already ingested"),
                                             ("RECEIVED", "being ingested")])
def test_b3_4_an_ingested_pds_cannot_be_replaced(uploader, sources, status, why):
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2027", "product": "home", "status": status})
    with pytest.raises(Refused, match=why):
        uploader.pds("home", "CLA-HOME-2027", 10, USER)


def test_b3_4_a_failed_pds_can_be_uploaded_again_but_only_as_the_same_product(uploader, sources):
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2027", "product": "home", "status": "FAILED"})

    assert uploader.pds("home", "CLA-HOME-2027", 10, USER).key == "home/CLA-HOME-2027.md"
    with pytest.raises(Refused, match="as a home PDS"):
        uploader.pds("motor", "CLA-HOME-2027", 10, USER)


# --- claim upload links ---

def files(*names, size=10):
    return [{"name": name, "size": size} for name in names]


def test_a_claims_files_go_to_a_new_inbox_folder_with_the_claim_file_last(uploader):
    signed = uploader.claim("CLM-2026-000101", files("claim-CLM-2026-000101.json", "docs/photo-1.txt", "docs/quote.txt"), USER)

    assert signed["folder"] == "portal/20261210T093000Z-CLM-2026-000101"
    assert [u["name"] for u in signed["uploads"]] == ["docs/photo-1.txt", "docs/quote.txt", "claim-CLM-2026-000101.json"]
    assert signed["uploads"][-1]["key"] == "portal/20261210T093000Z-CLM-2026-000101/claim-CLM-2026-000101.json"
    assert all(u["fields"]["x-amz-meta-uploaded-by"] == USER for u in signed["uploads"])


@pytest.mark.parametrize(
    ("claim_id", "names", "why"),
    [
        ("CLM 1", ["claim-CLM 1.json"], "claim_id"),
        ("CLM-1", [], "Choose"),
        ("CLM-1", ["docs/photo.txt"], "Include the claim file"),
        ("CLM-1", ["claim-CLM-1.json", "../other/secret.txt"], "can't be used"),
        ("CLM-1", ["claim-CLM-1.json", "/etc/passwd"], "can't be used"),
        ("CLM-1", ["claim-CLM-1.json", "docs/a.txt", "docs/a.txt"], "same name"),
        ("CLM-1", ["claim-CLM-1.json", "claim-CLM-2.json"], "second claim"),
        ("CLM-1", ["claim-CLM-1.json"] + [f"docs/{n}.txt" for n in range(30)], "at most"),
    ],
)
def test_bad_claim_uploads_are_refused_with_a_reason(uploader, claim_id, names, why):
    with pytest.raises(Refused, match=why):
        uploader.claim(claim_id, files(*names), USER)


def test_an_oversized_attachment_is_refused(uploader):
    with pytest.raises(Refused, match="between"):
        uploader.claim("CLM-1", files("claim-CLM-1.json") + [{"name": "docs/big.jpg", "size": 11 * 1024 * 1024}], USER)


# --- PDS library and PDF ---

def test_the_library_lists_each_pds_with_its_status_and_problems(reader, sources):
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2027", "product": "home", "status": "READY",
                               "received_at": "2026-12-10T01:00:00+00:00", "bundle": {"exclusions": 97},
                               "source": {"uploaded_by": USER}})
    sources.pds.put_item(Item={"pds_id": "CLA-MOTOR-2027", "product": "motor", "status": "FAILED",
                               "received_at": "2026-12-10T02:00:00+00:00",
                               "problems": ["motor PDSs cannot be built yet"]})

    rows = [r for r in reader.list_pds() if r["pds_id"].endswith("2027")]

    assert [r["pds_id"] for r in rows] == ["CLA-MOTOR-2027", "CLA-HOME-2027"]
    assert rows[0]["problems"] == ["motor PDSs cannot be built yet"]
    assert rows[1]["exclusions"] == 97 and rows[1]["uploaded_by"] == USER


def test_the_pdf_is_built_from_the_exact_version_ingestion_recorded(reader, sources):
    first = sources.s3.put_object(Bucket=SOURCES, Key="home/CLA-HOME-2027.md", Body=PDS_MD.encode())
    sources.s3.put_object(Bucket=SOURCES, Key="home/CLA-HOME-2027.md", Body=b"# A later upload")
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2027", "product": "home", "status": "READY",
                               "source": {"bucket": SOURCES, "key": "home/CLA-HOME-2027.md",
                                          "version_id": first["VersionId"]}})

    assert reader.pds_markdown("CLA-HOME-2027") == PDS_MD


def test_a_pds_registered_before_ingestion_is_found_at_its_usual_key(reader, sources):
    sources.s3.put_object(Bucket=SOURCES, Key="home/CLA-HOME-2024.md", Body=PDS_MD.encode())
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2024", "product": "home", "status": "READY", "adopted": True})

    assert reader.pds_markdown("CLA-HOME-2024") == PDS_MD


def test_a_pds_that_was_never_ingested_or_has_no_source_is_not_found(reader, sources):
    with pytest.raises(NotFound):
        reader.pds_markdown("CLA-MOTOR-2026")
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2030", "product": "home", "status": "READY"})
    with pytest.raises(NotFound):
        reader.pds_markdown("CLA-HOME-2030")


def test_the_pdf_has_the_pds_text_and_an_outline():
    pdf = markdown_to_pdf(PDS_MD, "CLA-HOME-2027")

    assert pdf.startswith(b"%PDF")
    assert b"/Outlines" in pdf
    assert b"CLA-HOME-2027" in pdf


def test_intake_results_are_read_for_one_upload_folder_only(reader, sources):
    for folder, outcome in (("portal/A-CLM-1", "REJECTED"), ("portal/B-CLM-2", "ACCEPTED")):
        sources.intake_log.put_item(Item={"intake_id": f"s3://{INBOX}/{folder}/claim.json#1", "source": f"s3://{INBOX}/{folder}/claim.json",
                                          "outcome": outcome, "reasons": ["attachment not found: docs/a.txt"],
                                          "recorded_at": "2026-12-10T09:31:00+00:00"})

    results = reader.intake_results("portal/A-CLM-1")

    assert [r["outcome"] for r in results] == ["REJECTED"]


# --- the API ---

def test_the_api_signs_uploads_and_serves_pdfs(reader, uploader, sources):
    sources.s3.put_object(Bucket=SOURCES, Key="home/CLA-HOME-2024.md", Body=PDS_MD.encode())
    sources.pds.put_item(Item={"pds_id": "CLA-HOME-2024", "product": "home", "status": "READY", "adopted": True})
    client = TestClient(create_app(reader, AuthConfig(local_user=USER), uploader))

    link = client.post("/api/uploads/pds", json={"product": "home", "pds_id": "CLA-HOME-2027", "size": 5})
    assert link.status_code == 200 and link.json()["fields"]["x-amz-meta-uploaded-by"] == USER

    refused = client.post("/api/uploads/pds", json={"product": "home", "pds_id": "CLA-HOME-2024", "size": 5})
    assert refused.status_code == 422 and "already ingested" in refused.json()["detail"]

    pdf = client.get("/api/pds/CLA-HOME-2024/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    assert client.get("/api/pds/CLA-MOTOR-2026/pdf").status_code == 404
    assert "CLA-HOME-2024" in [row["pds_id"] for row in client.get("/api/pds").json()]


def test_only_the_upload_and_review_routes_accept_anything_but_get(reader):
    routes = create_app(reader).routes
    writes = sorted(route.path for route in routes if route.path.startswith("/api") and route.methods - {"GET", "HEAD"})

    assert writes == ["/api/claims/{claim_id}/review", "/api/uploads/claim", "/api/uploads/pds"]
