"""The coverage agent's loop, with a scripted model and an in-memory PDS. No model is called."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

from coverage.agent import CHAIN_FIRST, find_cover
from coverage.chain import check_chain, self_links
from coverage.citations import check_citations, cite, unread_terms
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
ANSWER = {"clause": "1", "title": "Fire", "reason": "Fire.", "citations": [{"path": "covers/fire.md", "lines": "2"}]}


class FakeS3:
    def get_object(self, Bucket, Key):  # noqa: N803 - boto3's argument names
        return {"Body": io.BytesIO(PDS[Key.split("/", 1)[1]].encode()), "ETag": '"etag"'}


def call(name: str, tool_input: dict, n: int = 0) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=f"{name}-{n}", name=name, input=tool_input)


def scripted(*turns: list) -> tuple[SimpleNamespace, list]:
    """A client whose replies are the given tool calls, one list per turn. Records what it was sent."""
    replies, sent = iter(turns), []

    def create(**kwargs):
        sent.append([dict(m) for m in kwargs["messages"]])
        return SimpleNamespace(stop_reason="tool_use", content=next(replies))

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
