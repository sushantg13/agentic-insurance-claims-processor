"""The coverage agent's loop, with a scripted model and an in-memory PDS. No model is called."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

from coverage.agent import CALL_ANSWER, CHAIN_FIRST, NoAnswer, find_cover
from coverage.chain import check_chain, self_links
from coverage.citations import check_citations, check_items, cite, item_warnings, unread_terms
from coverage.knowledge import Knowledge

FACTS = ["A heater set the curtains alight.", "The curtains burnt."]
POLICY = {"policy_id": "POL-1", "product": "home", "cover": "building_and_contents", "pds_id": "PDS-1"}
PDS = {
    "index.md": "# Index\n* [Covers](covers/index.md)",
    "covers/fire.md": "# Fire\nWe cover fire.",
}
CHAIN = {
    "links": [
        {"says": "A heater set the curtains alight", "fact_ids": ["F1"]},
        {"says": "The curtains burnt", "fact_ids": ["F2"], "linked_by": "F1"},
    ],
    "other_causes": [],
    "items": [{"item": "curtains", "where": "not stated", "fact_ids": ["F2"]}],
}
CURTAINS = {"item": 1, "insured": True, "claimed": True, "path": "index.md", "lines": "1", "words": "Index"}
ANSWER = {
    "clause": "1",
    "title": "Fire",
    "reason": "Fire.",
    "citations": [{"path": "covers/fire.md", "lines": "2"}],
    "items": [CURTAINS],
}


class FakeS3:
    def get_object(self, Bucket, Key):  # noqa: N803 - boto3's argument names
        return {"Body": io.BytesIO(PDS[Key.split("/", 1)[1]].encode()), "ETag": '"etag"'}


def call(name: str, tool_input: dict, n: int = 0) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=f"{name}-{n}", name=name, input=tool_input)


def scripted(*turns: list) -> tuple[SimpleNamespace, list]:
    """A client whose replies are the given tool calls, one list per turn, or text that ends the turn.

    Records what it was sent.
    """
    replies, sent = iter(turns), []

    def create(**kwargs):
        sent.append([dict(m) for m in kwargs["messages"]])
        reply = next(replies)
        if isinstance(reply, str):
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=reply)])
        return SimpleNamespace(stop_reason="tool_use", content=reply)

    return SimpleNamespace(messages=SimpleNamespace(create=create)), sent


def run(client) -> tuple:
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")
    return find_cover(client, "model", knowledge, FACTS, POLICY), knowledge


def test_index_md_is_in_the_first_message_and_counts_as_read():
    client, sent = scripted(
        [call("chain", CHAIN)],
        [call("answer", {**ANSWER, "citations": [{"path": "index.md", "lines": "1"}]})],
    )

    result, knowledge = run(client)

    first = sent[0][0]["content"]
    assert "<pds_index>\n=== index.md ===\n1| # Index" in first
    assert "F1. A heater set the curtains alight." in first
    assert [r.path for r in knowledge.reads] == ["index.md"]
    assert result.citations[0].text == "# Index"


def test_read_before_chain_is_refused_and_nothing_is_read():
    client, sent = scripted(
        [call("read", {"why": "fire cover", "paths": ["covers/fire.md"]})],
        [call("chain", CHAIN)],
        [call("read", {"why": "fire cover", "paths": ["covers/fire.md"]}, n=1)],
        [call("answer", ANSWER)],
    )

    result, knowledge = run(client)

    refused = sent[1][-1]["content"][0]
    assert refused["is_error"] and refused["content"] == CHAIN_FIRST
    assert result.steps[0].detail == "refused: no chain yet"
    assert [r.path for r in knowledge.reads] == ["index.md", "covers/fire.md"]
    assert result.chain == CHAIN


def test_answer_before_chain_is_refused():
    on_index = {**ANSWER, "citations": [{"path": "index.md", "lines": "1"}]}
    client, sent = scripted([call("answer", on_index)], [call("chain", CHAIN)], [call("answer", on_index, n=1)])

    result, _ = run(client)

    assert sent[1][-1]["content"][0]["content"] == CHAIN_FIRST
    assert [step.tool for step in result.steps] == ["answer", "chain", "answer"]


def test_chain_and_read_in_one_reply_are_both_accepted():
    client, _ = scripted(
        [call("chain", CHAIN), call("read", {"why": "fire cover", "paths": ["covers/fire.md"]})],
        [call("answer", ANSWER)],
    )

    result, _ = run(client)

    assert result.answer == ANSWER
    assert [step.tool for step in result.steps] == ["chain", "read", "answer"]


def test_a_bad_chain_is_sent_back_and_the_corrected_one_kept():
    bad = {**CHAIN, "items": [{"item": "curtains", "where": "not stated", "fact_ids": ["F9"]}]}
    client, sent = scripted(
        [call("chain", bad)],
        [call("chain", CHAIN, n=1), call("read", {"why": "fire cover", "paths": ["covers/fire.md"]})],
        [call("answer", ANSWER)],
    )

    result, _ = run(client)

    fix = sent[1][-1]["content"][0]
    assert fix["is_error"] and "items 1: F9 is not a fact; the facts are F1-F2" in fix["content"]
    assert result.chain == CHAIN


def test_chain_checks():
    assert check_chain(CHAIN, fact_count=2) == []
    assert check_chain({"links": [], "other_causes": [], "items": []}, 2) == [
        "give at least one link, starting with the first cause"
    ]

    no_facts = {**CHAIN, "other_causes": [{"says": "an old heater fault", "fact_ids": []}]}
    assert check_chain(no_facts, 2) == ["other_causes 1: give the facts it rests on"]

    unlinked = {**CHAIN, "links": [CHAIN["links"][0], {"says": "The curtains burnt", "fact_ids": ["F2"]}]}
    message = 'links 2: linked_by must be a fact that says the step before caused it, or "inferred"'
    assert check_chain(unlinked, 2) == [message]

    inferred = {**CHAIN, "links": [CHAIN["links"][0], {**CHAIN["links"][1], "linked_by": "inferred"}]}
    assert check_chain(inferred, 2) == []


def test_a_link_backed_only_by_its_own_fact_is_warned_about():
    own = {**CHAIN, "links": [CHAIN["links"][0], {**CHAIN["links"][1], "linked_by": "F2"}]}

    assert self_links(CHAIN) == []
    assert self_links(own) == ["chain link 2 is linked by its own fact F2; check F2 says what caused it"]


def test_self_link_warning_reaches_the_result():
    own = {**CHAIN, "links": [CHAIN["links"][0], {**CHAIN["links"][1], "linked_by": "F2"}]}
    client, _ = scripted(
        [call("chain", own), call("read", {"why": "fire cover", "paths": ["covers/fire.md"]})],
        [call("answer", ANSWER)],
    )

    result, _ = run(client)

    assert result.warnings == ["chain link 2 is linked by its own fact F2; check F2 says what caused it"]


def test_only_terms_linked_from_the_cover_clause_are_warned_about():
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")
    knowledge.files = {
        "covers/fire.md": "### 1 Fire\n\n#### 1.1 What we provide\nWe cover [Fire](../glossary/fire.md).",
        "property/home.md": "### 2 Home\nWe cover your [Home](../glossary/home.md).",
    }
    cited = [cite({"path": "covers/fire.md", "lines": "4"}, knowledge)]
    cited.append(cite({"path": "property/home.md", "lines": "2"}, knowledge))

    assert unread_terms("1", cited, knowledge) == ["citation 1 links to glossary/fire.md, which was not read"]
    assert unread_terms("none", cited, knowledge) == []


@pytest.mark.parametrize(
    "chain, problem",
    [
        ({**CHAIN, "items": '[{"item": "curtains"}]'}, "items must be a list of objects"),
        ({**CHAIN, "other_causes": ["an old heater fault"]}, "other_causes 1 must be an object"),
        ({**CHAIN, "items": [{"item": "curtains", "fact_ids": "F2"}]}, "items 1: fact_ids must be a list"),
    ],
)
def test_a_chain_in_the_wrong_shape_is_sent_back_not_crashed_on(chain, problem):
    problems = check_chain(chain, fact_count=2)

    assert len(problems) == 1 and problems[0].startswith(problem)


def test_odd_values_inside_a_chain_are_problems_not_crashes():
    links = [{"says": "fire", "fact_ids": [1]}, {"says": "burnt", "fact_ids": ["F2"], "linked_by": ["F1"]}]
    odd = {**CHAIN, "links": links}

    assert check_chain(odd, fact_count=2) == [
        "links 1: 1 is not a fact; the facts are F1-F2",
        'links 2: linked_by must be a fact that says the step before caused it, or "inferred"',
    ]


def test_a_citation_sent_as_text_is_a_problem():
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")

    assert check_citations({**ANSWER, "citations": ["covers/fire.md lines 2"]}, knowledge) == (
        [],
        ["citation 1 must be an object with a path and lines"],
    )
    assert check_citations({**ANSWER, "citations": "covers/fire.md"}, knowledge)[1] == [
        "citations must be a list of objects, each with a path and lines"
    ]


def insured_items(entries: list, clause: str = "3.1") -> tuple:
    """check_items on a house with a burnt wall and a burnt car, against a made-up what-is-insured clause."""
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")
    knowledge.files = {
        "property/home.md": (
            "### 3.1 Home\nWe cover your [Home](../glossary/home.md), including:\n- coverings fixed to walls;"
        )
    }
    chain_items = [{"item": "wall", "where": "kitchen", "fact_ids": ["F1"]}, {"item": "car", "where": "driveway"}]
    return check_items({"clause": clause, "items": entries}, chain_items, knowledge)


WALL = {"item": 1, "insured": True, "claimed": True, "path": "property/home.md", "lines": "2", "words": "your Home"}
CAR = {"item": 2, "insured": False, "claimed": True, "why": "A car is not on the list of what is insured."}


def test_each_item_gets_its_own_lines_and_an_uninsured_item_cites_nothing():
    items, problems = insured_items([WALL, CAR])

    assert problems == []
    assert items[0].words == "your Home" and items[0].citation.lines == "2"
    assert not items[1].insured and items[1].citation is None


@pytest.mark.parametrize(
    "entries, problem",
    [
        ([WALL], "item 2 (car) has no entry in items"),
        ([WALL, CAR, {**CAR}], "items 3: item 2 is given twice"),
        ([WALL, CAR, {**CAR, "item": 3}], "items 3: item must be the number of a damaged item in the chain, 1-2"),
        ([{**WALL, "words": "the house"}, CAR], 'items 1: "the house" is not in property/home.md lines 2'),
        ([{**WALL, "words": ""}, CAR], "items 1: give the words in the cited lines that cover the item"),
        ([{**WALL, "insured": "yes"}, CAR], "items 1: insured must be true or false"),
        ([{**WALL, "claimed": None}, CAR], "items 1: claimed must be true or false"),
        ([WALL, {**CAR, "why": ""}], "items 2: give a why: one sentence on why it is not Insured Property"),
        ([{**WALL, "lines": "9"}, CAR], "items 1: property/home.md has lines 1-3"),
        ([{**WALL, "insured": False, "why": "Not listed."}, CAR], "a cover was chosen but no damaged item is insured"),
    ],
)
def test_item_problems(entries, problem):
    _, problems = insured_items(entries)

    assert len(problems) == 1 and problems[0].startswith(problem)


def test_words_may_span_the_cited_lines_and_ignore_case_and_links():
    wall = {**WALL, "lines": "2-3", "words": "home), including: - Coverings fixed to walls"}

    message = 'items 1: "home), including: - Coverings fixed to walls" is not in property/home.md lines 2-3'
    assert insured_items([wall, CAR])[1] == [message]
    assert insured_items([{**wall, "words": "Home, including: - coverings fixed to walls"}, CAR])[1] == []


def test_items_are_not_checked_when_no_cover_is_chosen():
    assert insured_items([], clause="none") == ([], [])


def test_a_missing_item_is_sent_back_with_the_answer():
    client, sent = scripted(
        [call("chain", CHAIN)],
        [call("answer", {**ANSWER, "items": [], "citations": [{"path": "index.md", "lines": "1"}]})],
        [call("answer", {**ANSWER, "citations": [{"path": "index.md", "lines": "1"}]}, n=1)],
    )

    result, _ = run(client)

    assert "item 1 (curtains) has no entry in items" in sent[2][-1]["content"][0]["content"]
    assert [entry.words for entry in result.items] == ["Index"]


ON_INDEX = {**ANSWER, "citations": [{"path": "index.md", "lines": "1"}]}
NOT_IN_FILE = {**ON_INDEX, "citations": [{"path": "index.md", "lines": "9"}]}


def test_an_answer_written_as_text_gets_one_reminder():
    client, sent = scripted([call("chain", CHAIN)], "It is the fire cover, 1.", [call("answer", ON_INDEX)])

    result, _ = run(client)

    assert sent[2][-1] == {"role": "user", "content": CALL_ANSWER}
    assert [step.detail for step in result.steps][1] == "reminded to call answer"
    assert result.answer == ON_INDEX


def test_a_second_answer_written_as_text_stops_the_run():
    client, _ = scripted([call("chain", CHAIN)], "It is 1.", "Still 1.")

    with pytest.raises(NoAnswer, match="stopped without answering, twice"):
        run(client)


def test_tool_calls_marked_end_turn_are_still_run():
    client, sent = scripted([call("chain", CHAIN)], [call("answer", ON_INDEX)])
    create = client.messages.create
    client.messages.create = lambda **kwargs: SimpleNamespace(**{**vars(create(**kwargs)), "stop_reason": "end_turn"})

    result, _ = run(client)

    assert result.answer == ON_INDEX
    assert sent[1][-1]["content"][0]["type"] == "tool_result"


def test_a_reply_cut_short_stops_the_run():
    client, _ = scripted([call("chain", CHAIN)])
    create = client.messages.create
    client.messages.create = lambda **kwargs: SimpleNamespace(**{**vars(create(**kwargs)), "stop_reason": "max_tokens"})

    with pytest.raises(NoAnswer, match="stop_reason max_tokens"):
        run(client)


def test_citations_are_sent_back_twice_then_the_run_stops():
    bad = [call("answer", NOT_IN_FILE, n) for n in range(3)]
    client, _ = scripted([call("chain", CHAIN)], *[[b] for b in bad])

    with pytest.raises(NoAnswer, match="citations failed 3 times"):
        run(client)


def test_an_answer_fixed_on_the_second_retry_stands():
    client, _ = scripted(
        [call("chain", CHAIN)],
        [call("answer", NOT_IN_FILE)],
        [call("answer", NOT_IN_FILE, n=1)],
        [call("answer", ON_INDEX, n=2)],
    )

    result, _ = run(client)

    assert result.answer == ON_INDEX


def test_too_many_lines_names_the_range_and_how_to_fix_it():
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")
    knowledge.files = {"property/contents.md": "\n".join(f"line {n}" for n in range(1, 10))}

    answer = {**ANSWER, "citations": [{"path": "property/contents.md", "lines": "2-7"}]}

    _, problems = check_citations(answer, knowledge)

    assert problems == [
        "citation 1: property/contents.md lines 2-7 is 6 lines; cite at most 4: "
        "only the lines with the words you rely on, or split it into two citations"
    ]


def test_uninsured_and_unclaimed_items_are_warned_about():
    items, problems = insured_items([{**WALL, "claimed": False}, CAR])
    chain_items = [{"item": "wall"}, {"item": "car"}]

    assert problems == []
    assert item_warnings(items, chain_items) == [
        "item 1 (wall) is insured but not claimed",
        "item 2 (car) marked not insured: A car is not on the list of what is insured.",
    ]


LIMITS_PDS = """### 3.2 Contents

#### 3.2.1 What is insured as 'Contents'?
- household electrical items;

#### 3.2.4 Limits for specific types of Contents
Computer equipment. $10,000 in total.
"""


@pytest.mark.parametrize(
    "lines, words, problem",
    [
        ("7", "Computer equipment", "items 1: property/contents.md lines 7 are under '3.2.4 Limits for specific"),
        ("4-7", "household electrical items", "items 1: property/contents.md lines 4-7 are under '3.2.4 Limits"),
        ("4", "household electrical items", None),
    ],
)
def test_item_lines_under_a_limits_heading_are_sent_back(lines, words, problem):
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")
    knowledge.files = {"property/contents.md": LIMITS_PDS}
    laptop = {**WALL, "path": "property/contents.md", "lines": lines, "words": words}

    _, problems = check_items({"clause": "4.3", "items": [laptop]}, [{"item": "laptop"}], knowledge)

    if problem is None:
        assert problems == []
    else:
        assert len(problems) == 1 and problems[0].startswith(problem)


def test_too_many_lines_for_an_item_does_not_suggest_splitting():
    knowledge = Knowledge(s3=FakeS3(), bucket="bucket", pds_id="PDS-1")
    knowledge.files = {"property/home.md": "\n".join(f"line {n}" for n in range(1, 10))}
    wall = {**WALL, "lines": "2-7", "words": "line 2"}

    _, problems = check_items({"clause": "1", "items": [wall]}, [{"item": "wall"}], knowledge)

    assert problems == [
        "items 1: property/home.md lines 2-7 is 6 lines; cite at most 4: "
        "only the lines with the words that cover this item"
    ]
