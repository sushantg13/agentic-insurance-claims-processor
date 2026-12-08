from types import SimpleNamespace

import pytest

from exclusions_agent.judge import (
    SYSTEM,
    NoJudgment,
    ask_claude,
    build_message,
    definitions_used,
    fact_ids,
    judge_exclusion,
    label,
)

FACTS = fact_ids([
    {"fact": "A storm hit the house.", "hedged": False},
    {"fact": "Rain came in through the damaged roof.", "hedged": False},
    {"fact": "The cracks may have been there before.", "hedged": True},
])


ABSENT = "It was not reported to police."


def condition(says):
    return {"says": says, "words": ["x"], "part": "wording", "absence": says == ABSENT}


def group(conditions, combine="all", exceptions=()):
    return {"conditions": [condition(says) for says in conditions], "combine": combine, "exceptions": list(exceptions)}


def answers(by_statement):
    """A fake model that answers by the statement in the message and records what it was asked."""
    asked = []

    def ask(message):
        says = message.split("<statement>")[1].split("</statement>")[0]
        asked.append(says)
        supports, opposes = by_statement[says]
        return {"supports": supports, "opposes": opposes, "reason": "because"}

    ask.asked = asked
    return ask


def test_the_prompt_is_read_from_its_file():
    assert SYSTEM.startswith("You judge one statement")


def test_facts_are_numbered_and_unsure_ones_marked():
    message = build_message(FACTS, "Rain caused the damage.", {})

    assert message == (
        "<facts>\n"
        "F1: A storm hit the house.\n"
        "F2: Rain came in through the damaged roof.\n"
        "F3: (unsure) The cracks may have been there before.\n"
        "</facts>\n"
        "<statement>Rain caused the damage.</statement>"
    )


def test_only_the_definitions_the_statement_names_are_sent():
    definitions = {"flood": "Flood means ...", "insured-event": "Insured Event means ..."}

    assert definitions_used("A Flood caused the damage.", definitions) == {"flood": "Flood means ..."}
    assert definitions_used("It was in connection with an Insured Event.", definitions) == {
        "insured-event": "Insured Event means ..."
    }


@pytest.mark.parametrize(
    "supports, opposes, expected",
    [(["F1"], [], "met"), ([], ["F2"], "not_met"), (["F1"], ["F2"], "disputed"), ([], [], "unknown")],
)
def test_code_labels_the_evidence(supports, opposes, expected):
    assert label({"supports": supports, "opposes": opposes}) == expected


def test_an_all_group_stops_at_the_first_condition_not_met():
    split = {"groups": [group(["Underground water caused it.", "They knew and did not fix it."])]}
    ask = answers({"Underground water caused it.": ([], ["F2"])})

    result = judge_exclusion(ask, FACTS, split, {}, {})

    assert result["result"] == "not_met"
    assert [c["label"] for c in result["groups"][0]["conditions"]] == ["not_met", "not_asked"]
    assert ask.asked == ["Underground water caused it."]


def test_every_condition_met_means_the_conditions_are_met_and_exceptions_are_passed_on():
    exception = {"says": "It caused an Insured Event.", "words": ["x"]}
    split = {"groups": [group(["A storm happened.", "Rain caused it."], exceptions=[exception])]}
    ask = answers({"A storm happened.": (["F1"], []), "Rain caused it.": (["F2"], [])})

    result = judge_exclusion(ask, FACTS, split, {}, {})

    assert result["result"] == "met"
    assert result["groups"][0]["exceptions"] == [exception]


def test_an_unknown_absence_condition_leaves_the_exclusion_unresolved():
    split = {"groups": [group(["A storm happened.", ABSENT])]}
    ask = answers({"A storm happened.": (["F1"], []), ABSENT: ([], [])})

    result = judge_exclusion(ask, FACTS, split, {}, {})

    assert result["result"] == "unresolved"
    assert result["groups"][0]["conditions"][1]["label"] == "unknown"


def test_an_unknown_condition_that_is_not_an_absence_was_not_shown_so_the_group_is_not_met():
    split = {"groups": [group(["A cyber attack happened.", "A storm happened."])]}
    ask = answers({"A cyber attack happened.": ([], [])})

    result = judge_exclusion(ask, FACTS, split, {}, {})

    assert result["result"] == "not_met"
    assert [c["label"] for c in result["groups"][0]["conditions"]] == ["unknown", "not_asked"]


def test_an_any_group_stops_at_the_first_condition_met():
    split = {"groups": [group(["A storm happened.", "A flood happened."], combine="any")]}
    ask = answers({"A storm happened.": (["F1"], [])})

    result = judge_exclusion(ask, FACTS, split, {}, {})

    assert result["result"] == "met"
    assert ask.asked == ["A storm happened."]


def test_one_group_met_is_enough_and_all_groups_not_met_is_not_met():
    ask = answers({"A storm happened.": (["F1"], []), "A flood happened.": ([], ["F1"])})

    either = {"groups": [group(["A flood happened."]), group(["A storm happened."])]}
    neither = {"groups": [group(["A flood happened."]), group(["A flood happened."])]}

    assert judge_exclusion(ask, FACTS, either, {}, {})["result"] == "met"
    assert judge_exclusion(ask, FACTS, neither, {}, {})["result"] == "not_met"


def test_the_same_sentence_is_judged_once_per_claim():
    shared = "They acted with consent."
    split = {"groups": [group([shared, "It was deliberate."]), group([shared, "It was reckless."])]}
    ask = answers({shared: ([], ["F1"])})
    cache = {}

    judge_exclusion(ask, FACTS, split, {}, cache)
    judge_exclusion(ask, FACTS, {"groups": [group([shared])]}, {}, cache)

    assert ask.asked == [shared]


def test_citing_a_fact_that_does_not_exist_is_an_error():
    split = {"groups": [group(["A storm happened."])]}

    with pytest.raises(NoJudgment, match="F9"):
        judge_exclusion(lambda message: {"supports": ["F9"], "opposes": [], "reason": ""}, FACTS, split, {}, {})


def test_a_reply_wrapped_in_a_json_fence_is_still_read():
    reply = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text='```json\n{"supports": [], "opposes": [], "reason": "x"}\n```')],
    )
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kwargs: reply))

    assert ask_claude(client, "model", "message") == {"supports": [], "opposes": [], "reason": "x"}
