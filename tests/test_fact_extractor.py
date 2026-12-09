import json
import re
from types import SimpleNamespace

import pytest
from conftest import make_claim, run_intake, upload_claim

from fact_extractor.llm import SYSTEM, NoFactSheet, ask_claude, build_message
from fact_extractor.process import FactExtractorDeps, RunOutcome, extract_facts
from fact_extractor.quotes import check_quotes, sources
from precheck.process import PrecheckDeps, precheck_claim
from screen.process import ScreenDeps, screen_claim


def fact(text, quote, source="narrative", hedged=False):
    return {"fact": text, "quote": quote, "source": source, "hedged": hedged}


DOOR = fact("The rear door had been forced.", "the rear door forced")
TV = fact("A television was taken.", "A television and a laptop were taken")
INVENTED = fact("The alarm was not set.", "the alarm was off")

SHEET = {"facts": [DOOR, TV], "form_mismatches": [], "contains_instructions": False}


# --- The quote check ---


def test_quote_found_in_its_source_is_kept():
    texts = sources(make_claim())

    assert check_quotes([DOOR], texts) == ([DOOR], [])


def test_invented_quote_is_dropped():
    assert check_quotes([INVENTED], sources(make_claim())) == ([], [INVENTED])


def test_quote_from_the_wrong_source_is_dropped():
    wrong_source = {**DOOR, "source": "attachment 1"}

    assert check_quotes([wrong_source], sources(make_claim())) == ([], [wrong_source])


def test_a_line_break_in_the_quote_still_matches():
    across_lines = {**TV, "quote": "A television and\na laptop were taken"}

    assert check_quotes([across_lines], sources(make_claim())) == ([across_lines], [])


def test_sources_are_cleaned_and_named_as_the_model_cites_them():
    claim = make_claim()
    claim["narrative"] = "The rear door was for​ced."

    assert sources(claim) == {
        "narrative": "The rear door was forced.",
        "incident_location": "Insured home, Adelaide SA",
        "reference_numbers": "police_event_number: SAPOL-2026-018842",
        "attachment 1": "Forced rear door lock and damaged frame.",
        "attachment 2": "Itemised list of stolen items.",
    }


# --- The system prompt ---


def test_every_quote_in_the_prompt_examples_is_in_its_example_text():
    """Guards the examples when the prompt is edited: they must follow the quote rule they teach."""
    examples = re.findall(r"<example>(.*?)</example>", SYSTEM, re.S)
    assert len(examples) >= 5
    for example in examples:
        texts = {
            "narrative": re.search(r"<narrative>(.*?)</narrative>", example, re.S).group(1),
            "incident_location": re.search(r"<incident_location>(.*?)</incident_location>", example, re.S).group(1),
        }
        for n, text in re.findall(r'<attachment number="(\d+)"[^>]*>(.*?)</attachment>', example, re.S):
            texts[f"attachment {n}"] = text
        sheet = json.loads(re.search(r"<output>(.*?)</output>", example, re.S).group(1))
        _, not_found = check_quotes(sheet["facts"] + sheet["form_mismatches"], texts)
        assert not_found == []


# --- The model call, with a fake client ---


def test_form_fields_go_outside_the_wrapper_and_claimant_text_inside():
    claim = make_claim()
    message = build_message(claim, "home", sources(claim))
    form, text = message.split("<claim_text>")

    assert "product: home" in form
    assert "event_type: theft" in form
    assert "claimed_amount_aud: 4300" in form
    assert "<reference_numbers>police_event_number: SAPOL-2026-018842</reference_numbers>" in text
    assert "<narrative>We came home to find the rear door forced." in text
    assert '<attachment number="2" type="other">Itemised list of stolen items.</attachment>' in text
    assert message.endswith("</claim_text>")


def test_missing_amount_is_shown_as_not_given():
    claim = make_claim(claimed_amount_aud=None)

    assert "claimed_amount_aud: not given" in build_message(claim, "home", sources(claim))


def fake_client(stop_reason="end_turn", text=json.dumps(SHEET)):
    response = SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])
    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        return response

    return SimpleNamespace(messages=SimpleNamespace(create=create)), sent


def test_system_prompt_and_model_are_sent():
    client, sent = fake_client()

    assert ask_claude(client, "au.anthropic.claude-sonnet-5", "the message") == SHEET
    assert sent["model"] == "au.anthropic.claude-sonnet-5"
    assert sent["system"] == SYSTEM
    assert sent["messages"] == [{"role": "user", "content": "the message"}]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_no_fact_sheet_from_the_model_is_raised(stop_reason):
    client, _ = fake_client(stop_reason=stop_reason)

    with pytest.raises(NoFactSheet):
        ask_claude(client, "au.anthropic.claude-sonnet-5", "the message")


@pytest.mark.parametrize("content", [[], [SimpleNamespace(type="text", text="not json")]])
def test_a_reply_without_a_json_sheet_is_no_fact_sheet(content):
    """Raised as NoFactSheet so the claim goes to NEEDS_REVIEW instead of being retried."""
    client, _ = fake_client()
    client.messages.create = lambda **kwargs: SimpleNamespace(stop_reason="end_turn", content=content)

    with pytest.raises(NoFactSheet):
        ask_claude(client, "au.anthropic.claude-sonnet-5", "the message")


def test_a_reference_number_can_be_quoted():
    fact = {"fact": "Police gave event number SAPOL-2026-018842.", "quote": "SAPOL-2026-018842"}
    fact["source"] = "reference_numbers"

    assert check_quotes([fact], sources(make_claim())) == ([fact], [])


# --- Against a screened claim ---


@pytest.fixture
def screened(aws):
    run_intake(aws, upload_claim(aws.s3, make_claim()))
    precheck_claim("CLM-2026-000101", PrecheckDeps(s3=aws.s3, claims=aws.claims, policies=aws.policies, pds=aws.pds))
    clear = {"malicious": False, "reason": "an ordinary account"}
    screen_claim("CLM-2026-000101", ScreenDeps(s3=aws.s3, claims=aws.claims, ask_model=lambda text: clear))
    return aws


def deps(aws, sheet=SHEET, sent=None):
    def ask_model(message):
        if sent is not None:
            sent.append(message)
        if isinstance(sheet, Exception):
            raise sheet
        return sheet

    return FactExtractorDeps(s3=aws.s3, claims=aws.claims, ask_model=ask_model, now=aws.deps.now)


def stored(aws):
    return aws.claims.get_item(Key={"claim_id": "CLM-2026-000101"})["Item"]


def test_screened_claim_becomes_extracted_with_its_facts(screened):
    sent = []
    assert extract_facts("CLM-2026-000101", deps(screened, sent=sent)) is RunOutcome.DONE

    item = stored(screened)
    assert item["status"] == "EXTRACTED"
    assert item["facts"]["facts"] == [DOOR, TV]
    assert item["facts"]["unsupported"] == []
    assert "product: home" in sent[0]


def test_invented_fact_is_kept_aside_as_unsupported(screened):
    extract_facts("CLM-2026-000101", deps(screened, {**SHEET, "facts": [DOOR, INVENTED]}))

    item = stored(screened)
    assert item["status"] == "EXTRACTED"
    assert item["facts"]["facts"] == [DOOR]
    assert item["facts"]["unsupported"] == [INVENTED]


def test_no_fact_passing_the_quote_check_needs_review(screened):
    extract_facts("CLM-2026-000101", deps(screened, {**SHEET, "facts": [INVENTED]}))

    item = stored(screened)
    assert item["status"] == "NEEDS_REVIEW"
    assert item["facts"]["review_reason"] == "no fact passed the quote check"


def test_text_addressed_to_an_ai_flags_the_claim(screened):
    extract_facts("CLM-2026-000101", deps(screened, {**SHEET, "contains_instructions": True}))

    assert stored(screened)["status"] == "FLAGGED"


def test_no_fact_sheet_from_the_model_needs_review(screened):
    extract_facts("CLM-2026-000101", deps(screened, NoFactSheet("stop_reason refusal")))

    item = stored(screened)
    assert item["status"] == "NEEDS_REVIEW"
    assert item["facts"]["review_reason"] == "no fact sheet from the model (stop_reason refusal)"


def test_model_error_leaves_the_claim_screened(screened):
    with pytest.raises(ConnectionError):
        extract_facts("CLM-2026-000101", deps(screened, ConnectionError("API down")))
    assert stored(screened)["status"] == "SCREENED"


def test_fact_extractor_runs_once_per_claim(screened):
    extract_facts("CLM-2026-000101", deps(screened))
    first = stored(screened)

    assert extract_facts("CLM-2026-000101", deps(screened, {**SHEET, "facts": [DOOR]})) is RunOutcome.ALREADY_DONE
    assert stored(screened) == first


def test_unknown_claim_is_not_created(aws):
    assert extract_facts("CLM-0000-000000", deps(aws)) is RunOutcome.NOT_FOUND
