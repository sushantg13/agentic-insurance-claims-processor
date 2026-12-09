import pytest

from pds_bundler.catalogue import build

FIRE = """---
type: "Insured Event"
x-claurich-clause: "4.1"
---

### 4.1 Fire

#### 4.1.1 What we provide

Cover for loss or damage caused by fire.[^pds]

#### 4.1.2 Exclusions

This cover does not apply to loss or damage
that you knew about:

- caused by [Storm](../glossary/storm.md) entering
  your home, for example:
  - via a cracked tile; or
  - under a door;
- to tennis courts.

If we find no fire, we will not pay to reinstate tiles.

#### 4.1.3 Waiting Period

48 hours after the Inception Date for bushfire.

[^pds]: The PDS, lines 1-20.
"""

LIGHTNING = """---
type: "Insured Event"
x-claurich-clause: "4.4"
---

### 4.4 Lightning

#### 4.4.2 Exclusions

This cover does not apply to loss or damage to fuses.
"""

QUAKE = """---
type: "Insured Event"
x-claurich-clause: "4.5"
---

### 4.5 Earthquake

#### 4.5.1 What we provide

Cover for earthquake.
"""

EARTH = """---
type: "General Exclusion"
x-claurich-clause: "8.16"
---

### 8.16 Earth movement

We will not cover loss caused by erosion,[^pds]
unless caused by [Storm](../glossary/storm.md).

[^pds]: The PDS, lines 30-31.
"""

STORM = """---
type: "Defined Term"
---

### Storm

**Storm** means a violent
disturbance of the atmosphere.[^pds]

[^pds]: The PDS, line 40.
"""


@pytest.fixture
def catalogue(tmp_path):
    for name, text in {
        "insured-events/4-1-fire.md": FIRE,
        "insured-events/4-4-lightning.md": LIGHTNING,
        "insured-events/4-5-earthquake.md": QUAKE,
        "general-exclusions/8-16-earth-movement.md": EARTH,
        "glossary/storm.md": STORM,
        "glossary/unused.md": STORM,
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    built = build(tmp_path)
    built["by_id"] = {entry["id"]: entry for entry in built["exclusions"]}
    return built


def test_each_bullet_is_an_exclusion_with_the_list_s_lead_in(catalogue):
    first = catalogue["by_id"]["4.1.2-b1"]

    assert first == {
        "id": "4.1.2-b1",
        "cover": "4.1",
        "text": "caused by Storm entering your home, for example: - via a cracked tile; or - under a door;",
        "lead_in": "This cover does not apply to loss or damage that you knew about:",
        "terms": ["storm"],
        "path": "insured-events/4-1-fire.md",
        "lines": "17-20",
    }
    assert catalogue["by_id"]["4.1.2-b2"]["text"] == "to tennis courts."


def test_a_paragraph_after_the_list_is_its_own_exclusion_without_the_lead_in(catalogue):
    paragraph = catalogue["by_id"]["4.1.2-p1"]

    assert paragraph["text"] == "If we find no fire, we will not pay to reinstate tiles."
    assert "lead_in" not in paragraph
    assert paragraph["lines"] == "23"


def test_a_section_without_a_list_is_one_exclusion(catalogue):
    assert catalogue["by_id"]["4.4.2"]["text"] == "This cover does not apply to loss or damage to fuses."


def test_a_general_exclusion_is_one_exclusion(catalogue):
    earth = catalogue["by_id"]["8.16"]

    assert earth["cover"] == "general"
    assert earth["text"] == "We will not cover loss caused by erosion, unless caused by Storm."
    assert earth["lines"] == "8-9"


def test_waiting_periods_are_kept_apart_with_their_hours(catalogue):
    assert catalogue["waiting_periods"] == {
        "4.1": {
            "id": "4.1.3",
            "text": "48 hours after the Inception Date for bushfire.",
            "hours": 48,
            "path": "insured-events/4-1-fire.md",
        }
    }


def test_a_cover_with_no_exclusions_heading_is_listed(catalogue):
    assert catalogue["covers_without_exclusions"] == ["4.5"]


def test_only_the_definitions_the_exclusions_use_are_kept(catalogue):
    assert catalogue["definitions"] == {"storm": "Storm means a violent disturbance of the atmosphere."}


def test_exclusions_are_in_clause_order(catalogue):
    assert [entry["id"] for entry in catalogue["exclusions"]] == ["4.1.2-b1", "4.1.2-b2", "4.1.2-p1", "4.4.2", "8.16"]
