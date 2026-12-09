import json
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pytest
from conftest import REGION
from moto import mock_aws

from pds_bundler import okf, products
from pds_bundler.descriptions import NoDescriptions, problems
from pds_bundler.process import BUNDLED, FAILED, RECEIVED, BundlerDeps, RunOutcome, bundle_pds

REPO = Path(__file__).resolve().parents[1]
SOURCES, KNOWLEDGE, DERIVED, PDS_TABLE = "test-pds-sources", "test-knowledge", "test-derived", "test-pds"
AT = datetime(2026, 12, 9, 1, 2, 3, tzinfo=timezone.utc)
MODEL = "test-model"

# The real PDS and its full config are V2's material, kept out of git. Tests that need them skip without them.
HOME_PDS = REPO / "pds-corpus" / "CLA-HOME-2024.md"
HOME_BUNDLE = REPO / "pds-corpus" / "CLA-HOME-2024"
HOME_CONFIG = REPO / "scripts" / "pds-config" / "CLA-HOME-2024.yaml"
needs_home = pytest.mark.skipif(not (HOME_PDS.exists() and HOME_BUNDLE.exists() and HOME_CONFIG.exists()),
                                reason="the CLA-HOME-2024 PDS, bundle and config are not here")


def home_config() -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(HOME_CONFIG.read_text(encoding="utf-8"))


def made_up_pds(sections=range(1, 13)) -> str:
    """A tiny PDS in the home layout: every section, one clause each, an Insured Event with exclusions,
    and a glossary."""
    out = ["# Example Home Insurance — Product Disclosure Statement", "",
           "Effective date 1 March 2027. Prepared 1 January 2027.", "", "## Summary of cover", "",
           "| Cover | Clause |", "|---|---|", "| Fire | 4.1 |", ""]
    for n in sections:
        out += [f"## {n}. Section {n}", ""]
        if n == 4:
            out += ["### 4.1 Fire", "", "#### 4.1.1 What we provide", "",
                    "Cover for loss or damage to the Home caused by fire. See clause 8.1.", "",
                    "#### 4.1.2 Exclusions", "", "This cover does not apply to loss or damage:", "",
                    "- caused by a candle left burning;", "- to a shed.", ""]
        elif n == 8:
            out += ["### 8.1 War", "", "Loss or damage caused by war.", ""]
        elif n == 10:
            out += ["**Home** means the building at the address shown.", "",
                    "**Contents** means things in the Home.", ""]
        else:
            out += [f"### {n}.1 Clause {n}", "", f"Text of clause {n}.1.", ""]
    return "\n".join(out)


def every_key(lines):
    return okf.description_keys(lines, {**products.template("home"), **products.settings(lines, "CLA-HOME-2027")})


class Model:
    """Answers with a description for every key it is shown, and counts its calls."""

    def __init__(self, skip=()):
        self.calls, self.skip = 0, set(skip)

    def __call__(self, product, message):
        self.calls += 1
        keys = [line.split('key="')[1].split('"')[0] for line in message.split("\n") if line.startswith("<concept ")]
        return {"descriptions": [{"key": k, "description": f"About {k}."} for k in keys if k not in self.skip],
                "usage": {"input_tokens": 10, "output_tokens": 5}}


@pytest.fixture
def aws(tmp_path):
    with mock_aws():
        s3 = boto3.client("s3", region_name=REGION)
        for bucket in (SOURCES, KNOWLEDGE, DERIVED):
            s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": REGION})
        dynamodb = boto3.resource("dynamodb", region_name=REGION)
        table = dynamodb.create_table(
            TableName=PDS_TABLE,
            KeySchema=[{"AttributeName": "pds_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pds_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield s3, table, tmp_path


def deps_for(aws, model):
    s3, table, tmp_path = aws
    return BundlerDeps(s3=s3, pds=table, knowledge_bucket=KNOWLEDGE, derived_bucket=DERIVED, ask=model,
                       model=MODEL, workdir=tmp_path / "work", now=lambda: AT)


def upload(aws, key, text):
    aws[0].put_object(Bucket=SOURCES, Key=key, Body=text.encode("utf-8"))


def keys_in(s3, bucket, prefix=""):
    return sorted(o["Key"] for o in s3.list_objects_v2(Bucket=bucket, Prefix=prefix).get("Contents", []))


# --- The bundle the pipeline uses, rebuilt by this code ---

@needs_home
def test_rebuilding_cla_home_2024_reproduces_the_published_bundle_byte_for_byte(tmp_path):
    cfg = {**home_config(), "source_path": "sample-data/pds/CLA-HOME-2024.md"}
    root = tmp_path / "CLA-HOME-2024"
    assert okf.build(HOME_PDS.read_bytes(), cfg, root, "2026-11-23T06:40:29Z") == []
    built = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.md")}
    published = {p.relative_to(HOME_BUNDLE).as_posix(): p.read_bytes() for p in HOME_BUNDLE.rglob("*.md")}
    assert built.keys() == published.keys()
    assert [name for name in built if built[name] != published[name]] == []


@needs_home
def test_the_home_template_and_front_page_give_the_config_cla_home_2024_was_built_with():
    cfg, lines = home_config(), okf.source_lines(HOME_PDS.read_bytes())
    derived = {**products.template("home"), **products.settings(lines, "CLA-HOME-2024")}
    assert derived == {k: v for k, v in cfg.items() if k not in ("descriptions", "source_path")}
    assert products.layout_problems(lines, products.template("home")) == []


@needs_home
def test_the_model_is_asked_for_exactly_the_descriptions_cla_home_2024_has():
    cfg, lines = home_config(), okf.source_lines(HOME_PDS.read_bytes())
    assert sorted(key for key, *_ in okf.description_keys(lines, cfg)) == sorted(cfg["descriptions"])


def test_the_check_finds_a_reworded_line(tmp_path):
    raw = made_up_pds().encode()
    lines = okf.source_lines(raw)
    cfg = {**products.template("home"), **products.settings(lines, "CLA-HOME-2027"), "source_path": "x.md"}
    root = tmp_path / "b"
    okf.build(raw, cfg, root, "2027-01-01T00:00:00Z")
    assert okf.check(raw, root) == []
    fire = next(root.rglob("4-1-fire.md"))
    fire.write_text(fire.read_text().replace("caused by fire", "caused by any fire"))
    assert [p for p in okf.check(raw, root) if p.startswith("TEXT")] == ["TEXT insured-events/4-1-fire.md: line 35 differs from the PDS"]


# --- The layout checks ---

def test_a_pds_in_the_home_layout_has_no_layout_problems():
    assert products.layout_problems(okf.source_lines(made_up_pds().encode()), products.template("home")) == []


def test_a_missing_section_is_a_layout_problem():
    found = products.layout_problems(okf.source_lines(made_up_pds(sections=range(1, 12)).encode()),
                                     products.template("home"))
    assert found == ["sections are 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11; the home layout has 1, 2, 3, 4, 5, 6, 7, 8, 9, "
                     "10, 11, 12 in that order"]


def test_the_front_page_gives_the_title_and_effective_date():
    assert products.settings(okf.source_lines(made_up_pds().encode()), "CLA-HOME-2027") == {
        "pds_id": "CLA-HOME-2027",
        "title": "Example Home Insurance PDS",
        "effective_date": "2027-03-01",
        "source_title": "Example Home Insurance PDS (CLA-HOME-2027), effective 1 March 2027",
    }


# --- The descriptions ---

def test_a_reply_missing_a_key_or_adding_one_is_refused():
    reply = {"descriptions": [{"key": "4.1", "description": "Fire."}, {"key": "9.9", "description": "No."}]}
    assert problems(reply, ["4.1", "8.1"]) == ["8.1: no description", "9.9: not a concept"]


# --- The stage ---

def test_a_home_pds_is_bundled_published_and_recorded(aws):
    model = Model()
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds())
    assert bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model)) == RunOutcome.BUNDLED

    s3, table, _ = aws
    published = keys_in(s3, KNOWLEDGE)
    assert "CLA-HOME-2027/insured-events/4-1-fire.md" in published and "CLA-HOME-2027/index.md" in published
    fire = s3.get_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2027/insured-events/4-1-fire.md")["Body"].read().decode()
    assert 'description: "About 4.1."' in fire
    assert f'generated: {{ by: "pds-bundler + {MODEL}", at: "2026-12-09T01:02:03Z" }}' in fire
    catalogue = json.loads(s3.get_object(Bucket=DERIVED, Key="CLA-HOME-2027/exclusions.json")["Body"].read())
    assert [e["id"] for e in catalogue["exclusions"]] == ["4.1.2-b1", "4.1.2-b2", "8.1"]

    item = table.get_item(Key={"pds_id": "CLA-HOME-2027"})["Item"]
    assert item["status"] == BUNDLED and item["product"] == "home"
    assert item["bundle"] == {"files": len(published), "exclusions": 3, "catalogue": "CLA-HOME-2027/exclusions.json"}
    assert item["descriptions_by"]["model"] == MODEL and model.calls == 1


def test_a_bundled_pds_is_not_built_again(aws):
    model = Model()
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds())
    bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model))
    assert bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model)) == RunOutcome.ALREADY_DONE
    assert model.calls == 1


def test_a_retry_after_a_failed_upload_reuses_the_saved_descriptions(aws):
    s3, table, _ = aws
    model = Model()
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds())
    s3.delete_bucket(Bucket=DERIVED)  # the catalogue upload fails after the bundle is in
    with pytest.raises(Exception):
        bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model))
    assert table.get_item(Key={"pds_id": "CLA-HOME-2027"})["Item"]["status"] == RECEIVED

    s3.create_bucket(Bucket=DERIVED, CreateBucketConfiguration={"LocationConstraint": REGION})
    assert bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model)) == RunOutcome.BUNDLED
    assert model.calls == 1  # the same descriptions and time, so the files already up are the same bytes


def test_a_pds_in_the_wrong_layout_fails_with_its_problems_and_nothing_is_published(aws):
    model = Model()
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds(sections=range(1, 12)))
    assert bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model)) == RunOutcome.FAILED
    item = aws[1].get_item(Key={"pds_id": "CLA-HOME-2027"})["Item"]
    assert item["status"] == FAILED and item["problems"][0].startswith("sections are 1, 2")
    assert keys_in(aws[0], KNOWLEDGE) == [] and model.calls == 0


def test_a_fixed_upload_after_a_failure_starts_again(aws):
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds(sections=range(1, 12)))
    bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, Model()))
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds())
    assert bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, Model())) == RunOutcome.BUNDLED
    assert "problems" not in aws[1].get_item(Key={"pds_id": "CLA-HOME-2027"})["Item"]


def test_a_motor_pds_is_refused_until_motor_has_a_builder(aws):
    upload(aws, "motor/CLA-MOTOR-2027.md", "# Motor")
    assert bundle_pds(SOURCES, "motor/CLA-MOTOR-2027.md", deps_for(aws, Model())) == RunOutcome.FAILED
    assert aws[1].get_item(Key={"pds_id": "CLA-MOTOR-2027"})["Item"]["problems"] == ["motor PDSs cannot be built yet"]


@pytest.mark.parametrize("key", ["CLA-HOME-2027.md", "home/notes.txt", "travel/CLA-TRAVEL-2027.md", "home/cla-home.md"])
def test_a_key_that_is_not_a_product_folder_and_pds_id_is_ignored(aws, key):
    upload(aws, key, made_up_pds())
    assert bundle_pds(SOURCES, key, deps_for(aws, Model())) == RunOutcome.IGNORED
    assert aws[1].scan()["Items"] == []


def test_a_pds_already_published_another_way_is_left_alone(aws):
    s3 = aws[0]
    s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2027/index.md", Body=b"# Published by a script")
    model = Model()
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds())
    assert bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, model)) == RunOutcome.FAILED
    assert keys_in(s3, KNOWLEDGE) == ["CLA-HOME-2027/index.md"] and model.calls == 0


def test_a_reply_with_a_missing_description_is_raised_so_the_lambda_retries(aws):
    upload(aws, "home/CLA-HOME-2027.md", made_up_pds())
    with pytest.raises(NoDescriptions, match="4.1: no description"):
        bundle_pds(SOURCES, "home/CLA-HOME-2027.md", deps_for(aws, Model(skip=["4.1"])))
    assert aws[1].get_item(Key={"pds_id": "CLA-HOME-2027"})["Item"]["status"] == RECEIVED
    assert keys_in(aws[0], KNOWLEDGE) == []
