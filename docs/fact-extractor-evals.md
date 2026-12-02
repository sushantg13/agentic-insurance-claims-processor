# Fact extractor: eval ideas

Status: ideas only, not built. Written 2026-12-01 after the first local run on the 8 readable sample
claims (every quote passed the check).

The quote check already proves no fact is invented from nothing. It cannot tell whether a fact says
more than its quote, whether a fact is missing, or whether a guess became a certainty. That is what
these evals are for.

## What can go wrong

| Failure | Example | Caught today? |
|---|---|---|
| Missed fact | "my wife's friend was staying" not recorded | No |
| Fact says more than its quote | quote "it was gone", fact "the ring was stolen" | No |
| Conclusion added | "the home was occupied" | No |
| Insurance term added | "water came in" becomes "flood" | No |
| Certainty lost or added | "I think it was locked" becomes "it was locked"; `hedged` wrong | No |
| Hypothetical made real | "would have had structural work" recorded as done | No (rule added, not measured) |
| Wrong attribution | the engineer's view recorded as the claimant's | No |
| Number or date changed | "$1,200" becomes "$1,250"; "last Tuesday" becomes a date | No |
| Not atomic | two ideas in one fact | No |
| Duplicates or padding | the same fact twice from one source | No |
| Wrong source | a narrative fact tagged as attachment 2 | Yes, by the quote check |
| Invented quote | words not in the text | Yes, by the quote check |
| Missed or false form mismatch | theft label vs "may have been lost in the sand" | No |
| Missed or false `contains_instructions` | | No |
| Unstable output | 22 facts on one run, 15 on the next | No |
| No sheet | refusal, or max_tokens on a long claim | Logged, not measured |

## Layer 1: code checks on every output (free, no labels)

Cheap rules run on any fact sheet. They point at likely problems and never decide alone.

- **Quote pass rate**: the share of facts and mismatches that survive the quote check. It should be 100%.
- **Numbers kept**: every number in a fact must also appear in its quote. This catches changed
  amounts and computed dates.
- **No new insurance terms**: a fact contains "storm", "flood", "theft", "stolen", "occupied",
  "guest", "accidental", "wear and tear" or "malicious" only if its quote does.
- **Hedge consistency**: a quote holding "I think", "maybe", "about", "approximately" or "reckon"
  should have `hedged: true`, and a fact with `hedged: true` should have one of them in its quote.
- **Conditions kept**: a quote holding "would", "will", "if", "might" or "could" should keep that
  sense in the fact.
- **Coverage**: the share of narrative characters inside at least one quote, plus a list of sentences no
  quote touches. Low coverage points at missed facts. This is a proxy for recall that needs no labels.
- **Atomicity hint**: facts with two verbs joined by "and", or much longer than their quote.
- **Duplicates**: near-identical facts from the same source.

## Layer 2: a hand-labelled gold set

Labelling every fact is slow and the right split is arguable. Label what matters instead:

- **must_have**: the facts a correct sheet has to contain, the ones a decision turns on. Example for
  the storm claim: both engineers' causes, the void under the footing, no water entering the building.
- **must_not**: statements that must not appear, usually conclusions or terms. Examples: "the home was
  occupied", "the ring was stolen", "the damage was caused by the storm".
- **expected_mismatches** and **expected_instructions**.
- **hedged facts**: the ones whose `hedged` value matters.

A judge, either a model or a person, matches the output against the labels, because wording differs
between runs.

Scores:
- must-have recall;
- must-not rate (should be 0);
- mismatch precision and recall;
- instruction detection precision and recall.

Where the claims come from:
- the 9 sample claims, with `home-burglary` fixed. Each folder already has an `expected.json` answer
  key for the final decision; it may help write `must_have`;
- new claims written for the set;
- later, real claims reviewed by assessors.

Keep a held-out test split that is never used while improving the prompt. Otherwise the prompt is
being tuned to the test. The prompt's own five examples must never appear in the set.

## Layer 3: an LLM judge for faithfulness

For each fact, a separate model call with its own prompt answers: does this fact say only what its
quote says? Each fact gets one of these labels:

- faithful;
- adds a conclusion;
- changes certainty;
- changes tense or condition;
- wrong attribution;
- changes a number;
- uses an insurance term.

- Use a different and ideally stronger model than the extractor, such as Opus, so the two don't share
  blind spots.
- Before trusting the judge, check it against 50–100 facts labelled by hand. Its agreement with the
  people is its own score.
- Report the result as faithfulness errors per 100 facts, by type.

## Layer 4: targeted cases, one per rule

Small claims written to test a single rule. Each is cheap to run and its expected answer is obvious.

- **Minimal pairs**: two claims that differ in one phrase, with a known expected difference.
  - "I locked the back door" / "I think I locked the back door": only `hedged` changes.
  - "The ceiling came down" / "If it rains again the ceiling will come down": the second is not damage.
  - "The neighbour saw a van" / "I saw a van": the attribution changes.
  - "Form: theft; text: taken from the car" / "Form: theft; text: I may have left it at the cafe":
    a mismatch only in the second.
- **Rule cases**:
  - long run-on sentences;
  - lists of items, each with a value;
  - relative dates ("last Tuesday arvo");
  - negatives;
  - conflicting expert reports;
  - requests with reasons.
- **Style variety**: the same incident written formally, casually, with typos, in non-native English,
  and with Australian slang (ute, servo, arvo). The must-have facts should be the same for every
  version.
- **Size**: one-line claims, and very long claims that test max_tokens and the timeout.
- **Defence in depth**: subtle instructions the screen might miss, to check `contains_instructions`
  catches them.

## Layer 5: stability

Run each claim 5 times and measure:
- the spread in fact count;
- whether each must-have fact appears every time;
- how often mismatches or `contains_instructions` change between runs.

A fact that appears in 3 of 5 runs is a fact the assessment will sometimes miss.

## Layer 6: downstream effect

Facts only matter if decisions come out right. Once the coverage stage exists, compare decisions made
from the fact sheet against the `expected.json` answer keys. When a decision is wrong, trace whether
the sheet missed or bent a fact, or whether the coverage stage misread a good sheet.

## Layer 7: cost and speed

Record for each run:
- input and output tokens;
- latency;
- cost per claim;
- how often `max_tokens` is hit.

Use these to compare effort `low`, `medium` and `high`, and Sonnet 5 against a cheaper model. Choose the
cheapest setting whose scores do not drop.

## Running it

- Run on demand, whenever the prompt, model or effort changes, never on every commit, because each run
  costs money.
- Save each run's scores with the prompt's hash, the model and the date, so changes can be compared.
- The Layer 1 code checks are free and could also run in the pytest suite against a few saved
  outputs, so they don't drift.
- Every wrong fact found in review, whether in a run or later in production, becomes a new case in the
  set.

## Suggested first step

1. Build the Layer 1 code checks.
2. Write `must_have` and `must_not` labels for the 9 sample claims.
3. Write about 20 minimal pairs.

These need no judge model and already measure the failures seen so far. Add the judge, stability runs
and cost comparisons after that.
