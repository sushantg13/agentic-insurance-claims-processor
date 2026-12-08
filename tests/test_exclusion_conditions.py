import json
import re

import pytest

from exclusion_conditions import SYSTEM, build_message, check_split, split_catalogue

UNDERGROUND = {
    "id": "4.6.2-b3",
    "cover": "4.6",
    "lead_in": "This cover does not apply to loss or damage that you knew about and did not fix and loss or damage:",
    "text": "caused by underground (hydrostatic) water;",
    "terms": [],
}
CYBER = {
    "id": "8.12",
    "cover": "general",
    "text": "We will not Cover you for loss or damage of: - any computer used in connection with your Insured "
    "Property; or - any cyber attack on a third party, unless those circumstances cause an Insured Event.",
    "terms": ["insured-event"],
}
CATALOGUE = {
    "exclusions": [UNDERGROUND, CYBER],
    "definitions": {"insured-event": "Insured Event means a listed event."},
}


def condition(words, part="wording", absence=False):
    return {"says": "A plain sentence.", "words": words, "part": part, "absence": absence}


def group(conditions, exceptions=()):
    return {"conditions": conditions, "combine": "all", "exceptions": list(exceptions)}


UNDERGROUND_SPLIT = {
    "groups": [
        group([
            condition(["caused by underground (hydrostatic) water"]),
            condition(["you knew about and did not fix"], part="lead_in"),
        ])
    ]
}
CYBER_SPLIT = {
    "groups": [
        group([condition(["any computer used in connection with your Insured Property"])]),
        group(
            [condition(["any cyber attack on a third party"])],
            [{"says": "It caused an Insured Event.", "words": ["unless those circumstances cause an Insured Event"]}],
        ),
    ]
}


def test_the_prompt_is_read_from_its_file():
    assert SYSTEM.startswith("You split one insurance policy exclusion")


def test_the_message_holds_the_wording_and_definitions_and_nothing_about_a_claim():
    assert build_message(CYBER, CATALOGUE["definitions"]) == (
        f"<wording>{CYBER['text']}</wording>\n"
        '<definition term="insured-event">Insured Event means a listed event.</definition>'
    )


def test_a_bullet_s_lead_in_is_sent_apart_from_it():
    assert build_message(UNDERGROUND, {}).startswith(f"<lead_in>{UNDERGROUND['lead_in']}</lead_in>\n<wording>")


def test_a_split_whose_words_are_all_in_the_wording_has_no_problems():
    assert check_split(UNDERGROUND, UNDERGROUND_SPLIT) == []


def test_one_group_per_list_item_with_the_exception_on_its_own_item():
    assert check_split(CYBER, CYBER_SPLIT) == []


def test_words_match_ignoring_capitals_spacing_and_list_markers():
    across_items = condition(["Insured  Property; or\nany cyber attack"])

    assert check_split(CYBER, {"groups": [group([across_items])]}) == []


def test_a_hyphen_inside_a_word_is_kept():
    hyphened = {**UNDERGROUND, "text": "caused by a pot-belly stove;"}

    assert check_split(hyphened, {"groups": [group([condition(["pot-belly stove"])])]}) == []
    assert check_split(hyphened, {"groups": [group([condition(["pot belly stove"])])]}) != []


def test_every_phrase_of_a_condition_must_be_in_the_wording():
    split = {"groups": [group([condition(["caused by underground", "an old house"])])]}

    assert check_split(UNDERGROUND, split) == ["group 1 condition 1: 'an old house' is not in the wording"]


def test_one_condition_can_join_a_lead_in_phrase_and_a_wording_phrase():
    guest = {**UNDERGROUND, "lead_in": "We will not pay for loss or damage caused by:", "text": "you or your Guest;"}
    split = {"groups": [group([condition(["caused by", "you or your Guest"])])]}

    assert check_split(guest, split) == []


def test_empty_groups_conditions_and_words_are_problems():
    assert check_split(UNDERGROUND, {"groups": []}) == ["no groups"]
    assert check_split(UNDERGROUND, {"groups": [group([])]}) == ["group 1: no conditions"]
    assert check_split(UNDERGROUND, {"groups": [group([condition([])])]}) == ["group 1 condition 1: no words"]


def test_an_exception_not_in_the_wording_is_a_problem():
    split = {"groups": [group([condition(["any computer"])], [{"says": "x", "words": ["unless it rained"]}])]}

    assert check_split(CYBER, split) == ["group 1 exception 1: 'unless it rained' is not in the wording"]


def test_each_exclusion_is_split_and_checked_and_only_limits_which():
    sent = []

    def ask(message):
        sent.append(message)
        return UNDERGROUND_SPLIT

    splits = split_catalogue(ask, CATALOGUE, only={"4.6.2-b3"})

    assert list(splits) == ["4.6.2-b3"]
    assert splits["4.6.2-b3"]["problems"] == []
    assert len(sent) == 1


def test_a_reply_wrapped_in_a_json_fence_is_still_read():
    from types import SimpleNamespace

    from exclusion_conditions import ask_claude

    reply = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text='```json\n{"groups": []}\n```')],
    )
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kwargs: reply))

    assert ask_claude(client, "model", "message") == {"groups": []}


def test_a_sentence_that_refers_to_the_exclusion_itself_is_a_problem():
    said = {"says": "This exclusion does not apply if it caused an Insured Event.", "words": ["unless those circumstances cause an Insured Event"]}
    split = {"groups": [group([condition(["any computer"])], [said])]}

    assert check_split(CYBER, split) == [
        "group 1 exception 1: says 'This exclusion does not apply if it caused an Insured Event.' "
        "refers to the exclusion itself"
    ]


def _prompt_examples():
    """Each worked example in the prompt: its title, lead-in, wording and the split it shows."""
    examples = []
    for block in SYSTEM.split("\n**")[1:]:
        title = block.split("**")[0]
        lead_in = re.search(r'Lead-in: "(.*?)"\.', block, re.S)
        wording = re.search(r'Wording: "(.*?)"\n', block, re.S)
        start = block.index('{"groups"')
        split = json.JSONDecoder().raw_decode(block[start:])[0]
        entry = {"text": wording.group(1), "lead_in": lead_in.group(1) if lead_in else ""}
        examples.append(pytest.param(entry, split, id=title[:40]))
    return examples


@pytest.mark.parametrize("entry, split", _prompt_examples())
def test_every_example_in_the_prompt_passes_the_check(entry, split):
    assert check_split(entry, split) == []
