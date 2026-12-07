import boto3
import pytest
from conftest import REGION
from moto import mock_aws

from upload_pds import UploadStopped, catalogue_body, check_bundle, upload

KNOWLEDGE = "test-knowledge"


def concept(pds_id="CLA-HOME-2024", body="Text."):
    return f'---\ntype: "Defined Term"\nx-claurich-pds-id: "{pds_id}"\n---\n\n{body}\n'


@pytest.fixture
def bundle(tmp_path):
    """A tiny bundle: an index page with no frontmatter, and two linked concepts."""
    folder = tmp_path / "CLA-HOME-2024"
    (folder / "glossary").mkdir(parents=True)
    (folder / "index.md").write_text("# Index\n\n* [Theft](glossary/theft.md) - The definition.\n")
    (folder / "glossary" / "theft.md").write_text(concept(body="See [Police](police.md#meaning)."))
    (folder / "glossary" / "police.md").write_text(concept())
    return folder


@pytest.fixture
def s3():
    with mock_aws():
        client = boto3.client("s3", region_name=REGION)
        client.create_bucket(Bucket=KNOWLEDGE, CreateBucketConfiguration={"LocationConstraint": REGION})
        yield client


def keys(s3):
    return sorted(o["Key"] for o in s3.list_objects_v2(Bucket=KNOWLEDGE).get("Contents", []))


# --- The checks before upload ---


def test_a_sound_bundle_has_no_problems(bundle):
    assert check_bundle(bundle, "CLA-HOME-2024") == []


def test_a_bundle_filed_under_the_wrong_pds_id_is_refused(bundle):
    assert check_bundle(bundle, "CLA-HOME-2025") == [
        "glossary/police.md: frontmatter does not name CLA-HOME-2025",
        "glossary/theft.md: frontmatter does not name CLA-HOME-2025",
    ]


def test_a_broken_link_is_refused(bundle):
    (bundle / "glossary" / "theft.md").write_text(concept(body="See [Storm](storm.md)."))

    assert check_bundle(bundle, "CLA-HOME-2024") == ["glossary/theft.md: link storm.md does not point to a file in the bundle"]


def test_a_link_leaving_the_bundle_is_refused(bundle):
    other = bundle.parent / "CLA-MOTOR-2026"
    other.mkdir()
    (other / "index.md").write_text("# Motor\n")
    (bundle / "index.md").write_text("# Index\n\n* [Motor](../CLA-MOTOR-2026/index.md)\n")

    assert check_bundle(bundle, "CLA-HOME-2024") == [
        "index.md: link ../CLA-MOTOR-2026/index.md does not point to a file in the bundle"
    ]


def test_an_empty_folder_is_refused(tmp_path):
    assert check_bundle(tmp_path, "CLA-HOME-2024") == [f"no .md files in {tmp_path}"]


# --- The upload ---


def test_every_file_is_uploaded_under_the_pds_id(s3, bundle):
    assert upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle)) == (4, 0)
    assert keys(s3) == [
        "CLA-HOME-2024/derived/exclusions.json",
        "CLA-HOME-2024/glossary/police.md", "CLA-HOME-2024/glossary/theft.md",
        "CLA-HOME-2024/index.md",
    ]
    body = s3.get_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/glossary/police.md")["Body"].read()
    assert body == (bundle / "glossary" / "police.md").read_bytes()


def test_running_again_skips_files_already_there(s3, bundle):
    upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle))

    assert upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle)) == (0, 4)


def test_an_interrupted_upload_can_be_finished(s3, bundle):
    s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/index.md", Body=(bundle / "index.md").read_bytes())

    assert upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle)) == (3, 1)


def test_a_published_file_is_never_replaced(s3, bundle):
    upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle))
    (bundle / "glossary" / "theft.md").write_text(concept(body="A changed definition."))

    with pytest.raises(UploadStopped):
        upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle))
    body = s3.get_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/glossary/theft.md")["Body"].read()
    assert b"See [Police]" in body


def test_the_catalogue_is_uploaded_beside_the_bundle(s3, bundle):
    upload(s3, KNOWLEDGE, "CLA-HOME-2024", bundle, catalogue_body(bundle))

    body = s3.get_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/derived/exclusions.json")["Body"].read()
    assert body == catalogue_body(bundle)
