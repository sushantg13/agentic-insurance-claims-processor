import json

from seed_policies import load_register
from upload_claims import find_claim_folders, plan_uploads


def make_folder(tmp_path, name="home-burglary"):
    folder = tmp_path / name
    (folder / "docs").mkdir(parents=True)
    (folder / "claim-CLM-2026-000101.json").write_text("{}")
    (folder / "docs" / "photo-1.txt").write_text("photo")
    (folder / "docs" / "other-1.txt").write_text("list")
    (folder / "expected.json").write_text('{"outcome": "approved"}')
    return folder


def test_upload_plan_puts_attachments_first_claim_last_and_skips_answer_key(tmp_path):
    folder = make_folder(tmp_path)

    keys = [key for _, key in plan_uploads(folder)]

    assert keys == [
        "home-burglary/docs/other-1.txt",
        "home-burglary/docs/photo-1.txt",
        "home-burglary/claim-CLM-2026-000101.json",
    ]


def test_parent_folder_expands_to_its_claim_folders(tmp_path):
    make_folder(tmp_path, "b-claim")
    make_folder(tmp_path, "a-claim")
    (tmp_path / "not-a-claim").mkdir()

    folders = find_claim_folders([tmp_path])

    assert [f.name for f in folders] == ["a-claim", "b-claim"]


def test_register_policies_carry_holder_details(tmp_path):
    register = tmp_path / "register.json"
    register.write_text(
        json.dumps(
            {
                "register_version": "REG-TEST",
                "policyholders": [{"policyholder_id": "MEM-1", "name": "S. Williams", "email": "s@example.com"}],
                "policies": [{"policy_id": "POL-1", "policyholder_id": "MEM-1", "sum_insured_aud": 750000.5}],
            }
        )
    )

    [item] = load_register(register)

    assert item["holder_name"] == "S. Williams"
    assert item["register_version"] == "REG-TEST"
    assert str(item["sum_insured_aud"]) == "750000.5"


def test_conditions_are_uploaded_only_when_every_exclusion_has_a_clean_split():
    from upload_conditions import check

    catalogue = {"exclusions": [{"id": "8.12"}, {"id": "8.16"}]}
    clean = {"8.12": {"groups": [], "problems": []}, "8.16": {"groups": [], "problems": []}}

    assert check(catalogue, clean) == []
    assert check(catalogue, {"8.12": clean["8.12"]}) == ["8.16: no split"]
    assert check(catalogue, {**clean, "9.9": clean["8.12"]}) == ["9.9: not in the catalogue"]
    assert check(catalogue, {**clean, "8.16": {"groups": [], "problems": ["group 1: no conditions"]}}) == [
        "8.16: group 1: no conditions"
    ]


def test_each_conditions_upload_is_the_next_version():
    from upload_conditions import next_version

    assert next_version([]) == "v1.json"
    assert next_version(["v1.json", "v2.json", "notes.txt"]) == "v3.json"
    assert next_version(["v9.json", "v10.json"]) == "v11.json"  # by number, not by text
