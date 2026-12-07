# Exclusion screening with Jev

Status: built as the exclusions Lambda (`src/lambdas/exclusions/`); the exclusions agent that reads the
flagged exclusions is not built yet. Written 2026-12-07.

## The problem

A claim's cover (for example 4.6 Storm) has its own exclusions, and section 8 adds about 45 general
ones. Across all covers that is about 100 exclusions. Sending all of them to the exclusions agent
for every claim is slow, costly and noisy. So a cheap screen runs first, and the agent looks only
at the exclusions the screen flags.

The screen is TypeSafe's Jev (System One, model `jev-1.14.0`). It reads a state (the claim) and many
questions, and returns for each a probability of yes, called a noul. Each question is judged on its
own. Input costs $0.042 per million tokens, output is free, and a request holds up to 64k tokens.

## How we evaluated

- **Claims:** the four home claims whose coverage step already runs: fire, cigarette scorch, storm
  with subsidence, and burglary. Each claim's state is what coverage hands on: the cover, location,
  cause chain, damaged items and facts. The storm claim also carries the second engineer's view.
- **Answer key:** the exclusions each claim's `expected.json` says the decision must deal with.

  | Claim | Must flag |
  |---|---|
  | Fire | nothing |
  | Cigarette scorch | 4.1.2-b3 |
  | Storm with subsidence | 4.6.2-b3, 8.16, 8.19, 8.43 |
  | Burglary | nothing |

- **Bands:** 0.7 or more is likely; 0.3 to 0.7 is unsure; both go to the agent. Below 0.3 is
  dismissed. A missed must-flag is the serious failure, because the agent never sees it. An extra
  flag only costs the agent some reading.
- **Code checks first:** waiting periods, covers that don't apply and dates outside the term are
  decided in code and never sent to Jev. Liability-only exclusions are left out.
- **Fair comparison:** as TypeSafe advises, versions were compared in the same request where they
  fit, so each read exactly the same claim. Every run was run at least twice, because scores move
  a little between runs. Each request and response is saved in `jev-runs/`, and every script can
  replay the last run with `--replay`.

Four claims are far too few to tune or prove anything, and the project does not require the screen
to be perfect. The aim was a design that is sound, repeatable and cheap to build, not the best
score.

## What we tried

| Version | What Jev gets | Who writes the questions | Script |
|---|---|---|---|
| First try | one vague question per exclusion | code | `try_jev.py` (first version) |
| Split questions | each exclusion split into 1 to 3 plain trigger questions, with invented yes/no examples | written by hand per PDS | `try_jev.py`, `jev_questions.py` |
| A | the PDS wording, no criteria | code | `try_jev_variants.py` |
| B | split questions, no criteria | by hand | `try_jev_variants.py` |
| C | split questions with their invented examples | by hand | `try_jev_variants.py` |
| D | C, plus "a fact or report saying so is enough, even if disputed" | by hand | `try_jev_variants.py` |
| E | A, plus two fixed criteria sentences | code | `try_jev_variants.py` |
| F | split questions with the same two fixed criteria sentences | by hand | `try_jev_variants.py` |
| Elaborate v1 | the PDS wording with a task and five judging rules | code | `try_jev_elaborate.py` |
| Elaborate v2 | v1, with the bullet's lead-in sent as a separate field | code | `try_jev_elaborate.py` |
| Loop | v1, one request per exclusion, the exclusion in the state | code | `try_jev_loop.py` |
| Elaborate v3 | the bullet alone, plus rules on reading lead-ins with made-up examples | code | `try_jev_elaborate_v3.py` |
| Elaborate v4 | v3, plus a rule on technical words | code | `try_jev_elaborate_v3.py` |
| Elaborate v5 | v3, plus "one alternative joined by 'or' is enough" | code | `try_jev_elaborate_v3.py` |

## Results of the strong versions

Range of scores over all runs. ✗ is a miss (below 0.3).

| | F | D | v1 | v3 | **v5** |
|---|---|---|---|---|---|
| Runs | 2 | 2 | 6 | 4 | 2 |
| Storm 4.6.2-b3 | 0.82–0.83 | 0.86–0.87 | 0.10–0.18 ✗ | 0.93–0.95 | **0.92–0.94** |
| Storm 8.19 | 0.83–0.88 | 0.87–0.89 | 0.87–0.93 | 0.92–0.95 | **0.93–0.95** |
| Storm 8.16 | 0.99 | 0.99 | 0.81–0.85 | 0.68–0.77 | **0.92–0.94** |
| Storm 8.43 | 0.40–0.43 | 0.46–0.47 | 0.23–0.36 | 0.26–0.31 ✗ | **0.68–0.74** |
| Cigarette 4.1.2-b3 | 0.98 | 0.99 | 0.96–0.97 | 0.98 | **0.98** |
| Every must-flag caught, every run | yes | yes | no | no | **yes** |
| Lowest must-flag score | 0.40 | 0.46 | 0.10 | 0.26 | **0.68** |
| Extra flags | 8.6 Care (cigarette), unsure | none | 8.12 Cyber (burglary) once | 8.12 Cyber, unsure | 8.12 Cyber, unsure |
| Input tokens per claim | about 8k | about 8k | 19–22k | 30–35k | 31–37k |

Every version also flags 4.1.2-b1 (scorching without fire) on the cigarette claim, which is correct.
The fire claim is clean in all of them. The other versions were dropped: A and E were noisy and
borderline; B and C missed exclusions; v2 and the loop missed 4.6.2-b3.

## What we learned

1. **Invented examples in the criteria hurt.** They have no natural end, an agent writing them
   per PDS would write different ones each run, and they can echo the claim (version C).
2. **"Even if another report disagrees" is what lifts recall.** Claims often hold two expert
   views. A screen should flag an exclusion when either view supports it, and leave the
   weighing to the agent.
3. **If Jev should not weigh something, don't send it.** A bullet's lead-in (for example "that
   you knew about and did not fix") pulled 4.6.2-b3 down, even sent apart with a rule to ignore
   it. Sending the bullet alone, and explaining lead-ins in the judging rules, fixed it (v3).
4. **Alternatives need a rule.** Without "one alternative joined by 'or' is enough", Jev read 8.43's
   list of causes as all being required (v5).
5. **Splitting questions works, but costs a writer.** F and D did well, but someone has to write
   the questions for every PDS. That means an extra LLM agent in ingestion, whose output would
   change between runs.
6. **Ambiguous PDS wording gives an unsure score, and that is fine.** 8.12 Cyber excludes "loss
   of any computer", so a stolen laptop scores about 0.6. The agent sorts it out.

## The approach we are taking: elaborate v5

- **One question per exclusion, in the PDS's own wording.** For a bullet, the text is the bullet
  alone. The definitions of the terms it links to come with it.
- **The same task, judging rules and criteria for every exclusion and every PDS.** The rules cover
  reading literally, every condition must be present, one alternative is enough, facts only,
  disputed reports count, exceptions are checked later, and how a bullet finishes its lead-in.
- **All of it is built by code** from the PDS markdown (the exclusion headings), so ingestion
  needs no question-writing agent.
- **Code checks first:** waiting periods, covers and the policy term.
- **Bands:** likely and unsure go to the exclusions agent; below 0.3 is dismissed.
- **Cost:** about 35k input tokens per claim, roughly $0.0015, in one request.

v5 caught every must-flag in every run, with the widest margin (0.68 lowest), and needs no
per-PDS writing. F remains the fallback if v5 misses on new claims.

## Known limits

- **The judging rules were added after seeing failures on these same four claims.** The lead-in
  rule came after v1 missed 4.6.2-b3, and the alternatives rule after v3 missed 8.43. The rules are
  generic and their examples avoid this PDS, but it is still tuning on the test set.
- **Only two runs of v5, and only one claim (the cigarette) where an exclusion clearly applies.**
- **The lead-in conditions are not checked by Jev** (for example 4.6.2's "knew about and did not
  fix"). The exclusions agent checks them, or, where the facts don't record what the claimant
  knew, they are left as a known gap.
- **It relies on "Exclusion" headings in the PDS markdown.** A PDS laid out differently needs
  the LLM fallback.
- **A request holds 64k tokens.** At about 35k per claim, a PDS with many more exclusions would
  need its questions split across two requests.
