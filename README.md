# agentic-insurance-claims-processor

Agentic claim assessment for Claurich home and motor insurance, on AWS, provisioned with Terraform.

A claim dropped into S3 is checked, stored as write-once evidence and recorded in DynamoDB. The
precheck runs the eligibility checks that need no model and sets the always-route flags. The injection
screen and the fact extractor turn the claimant's text into a checked fact sheet. The coverage agent
finds the cover in the PDS, and the exclusion screen scores which exclusions could apply. The
exclusions agent and the decision are not built yet: the assessment worker is a placeholder that marks
the claim as being assessed.

## How a claim flows

```
claim folder ──upload──▶ inbox bucket ──ObjectCreated (.json)──▶ intake Lambda
                                                                   │ checks shape, policy, attachments
                                                                   │ duplicate / conflict detection
                                                                   ├─▶ evidence bucket (Object Lock, versioned)
                                                                   ├─▶ claims table (status RECEIVED)
                                                                   └─▶ intake-log table (every decision + reasons)
claims table stream ──Pipe (new RECEIVED items)──▶ precheck queue ──▶ precheck Lambda
                                                                   │ re-reads the evidence copy, checks its hash
                                                                   │ policy, PDS version, policy term, flags
                                                                   └─▶ claims table (PRECHECKED, INELIGIBLE or NEEDS_REVIEW)
claims table stream ──Pipe (updates to PRECHECKED)──▶ screen queue ──▶ screen Lambda
                                                                   │ code checks for hidden tricks in the free text
                                                                   │ Claude Sonnet 5: is the text malicious?
                                                                   └─▶ claims table (SCREENED, or FLAGGED for a person)
claims table stream ──Pipe (updates to SCREENED)──▶ fact extractor queue ──▶ fact extractor Lambda
                                                                   │ Claude Sonnet 5: every fact, each with its exact quote
                                                                   │ code drops any fact whose quote is not in the text
                                                                   └─▶ claims table (EXTRACTED, FLAGGED or NEEDS_REVIEW)
claims table stream ──Pipe (updates to EXTRACTED)──▶ coverage queue ──▶ coverage Lambda
                                                                   │ Claude Sonnet 5: the cause chain, then the cover in the PDS, citing its lines
                                                                   │ code checks every citation; the full working goes to the evidence bucket
                                                                   └─▶ claims table (COVERED, NO_COVER or NEEDS_REVIEW)
claims table stream ──Pipe (updates to COVERED)──▶ exclusions queue ──▶ exclusions Lambda
                                                                   │ code: the cover's waiting period
                                                                   │ Jev: every exclusion of the cover and the general ones, scored in one call
                                                                   └─▶ claims table (EXCLUSIONS_SCREENED)
claims table stream ──Pipe (updates to EXCLUSIONS_SCREENED)──▶ assessment queue ──▶ worker Lambda (status ASSESSING)
```

The claim's status drives the flow. Each pipe watches the claims table's stream for one status and
queues the claim for the next Lambda, so no Lambda sends messages to the next one itself.

| Resource | Purpose |
|---|---|
| Inbox bucket | Where claim folders are dropped. Uploads expire after 30 days. |
| Evidence bucket | The submission and attachments exactly as received, under `claims/<claim_id>/<sha256>/`. Object Lock in governance mode. |
| PDS sources bucket | Where a PDS's Markdown is uploaded, as `<product>/<pds_id>.md`, to be ingested. Versioned: every upload is kept. |
| Knowledge bucket | One folder per PDS, named by its `pds_id`, holding its OKF bundle. Its policy refuses overwrites and deletes: a new PDS version gets a new `pds_id`. |
| Derived bucket | What ingestion makes from each PDS, outside its bundle: `<pds_id>/exclusions.json` (the exclusion catalogue), `<pds_id>/splits/` and `<pds_id>/conditions.json`. Write-once like the knowledge bucket. The coverage agent cannot read it. |
| `claims` table | One item per lodged claim: status, policy, PDS id, hashes and evidence locations. Its stream feeds the queue. |
| `policies` table | The policy register, seeded from a JSON file. |
| `intake-log` table | Every intake decision: accepted, duplicate, conflict or rejected, with reasons. |
| `pds` table | One item per ingested PDS: product, status (RECEIVED, BUNDLED, READY or FAILED), problems, and what each ingestion stage made. Precheck sends on only claims whose PDS is READY. |
| Precheck queue | Claim ids waiting for the precheck. Dead-letter queue after 3 failed attempts. |
| Screen queue | Claim ids waiting for the injection screen. Dead-letter queue after 3 failed attempts. |
| Fact extractor queue | Claim ids waiting for the fact extractor. Dead-letter queue after 3 failed attempts. |
| Coverage queue | Claim ids waiting for the coverage agent. Dead-letter queue after 3 failed attempts. |
| Exclusions queue | Claim ids waiting for the exclusion screen. Dead-letter queue after 3 failed attempts. |
| Assessment queue | Claim ids waiting for the worker. Dead-letter queue after 3 failed attempts. |
| PDS conditions queue | Bundled PDS ids waiting for the conditions stage. Dead-letter queue after 3 failed attempts. |
| Failure queues | Intake and PDS-upload events that failed after Lambda's retries, and stream records any pipe could not deliver. |

Intake outcomes:

- **Accepted**: valid, policy belongs to the policyholder, attachments present. Stored and queued.
- **Duplicate**: the claim id is already lodged with identical content. Nothing changes.
- **Conflict**: the claim id is already lodged with different content. The original is kept.
- **Rejected**: invalid JSON or shape, unknown policy, wrong policyholder, or a missing attachment.
- **Ignored**: any file not named `claim-*.json`, such as an answer key.

Precheck outcomes, each stored on the claim with every check and its result:

- **PRECHECKED**: eligible. Goes on to assessment with any flags attached.
- **INELIGIBLE**: the incident's local date is outside the policy term. The assessment does not run.
- **NEEDS_REVIEW**: the data is wrong: evidence altered, policy missing or malformed, or a PDS that does
  not apply to the policy. A person must look first.

Flags never stop a claim. `high_value` (over $50,000) and `environmental_event` (storm, flood,
earthquake) are the always-route rules. `claim_value_unknown`, `claimed_exceeds_sum_insured`,
`incident_on_term_boundary` and `event_type_unusual_for_product` are for the assessment to weigh. The
waiting period is recorded as deferred: it is set per Insured Event, so it is checked once the cover is
known.

The injection screen reads the claimant's free text: the narrative, the incident location and the
attachment summaries. Code looks for hidden characters, the `<claim_text>` wrapper tag, long encoded
blocks and HTML comments. The text is then cleaned and sent to Claude Sonnet 5, which returns
`{"malicious": true|false, "reason": "..."}`. If either finds something, the claim becomes FLAGGED
and waits for a person: no AI stage reads its text, because only SCREENED claims go on to the fact
extractor. The reasons are kept on the claim under `screen`. If the model
cannot be reached, the claim stays PRECHECKED and ends in the screen dead-letter queue, so it never
reaches the assessment unscreened.

The fact extractor turns the same free text into a fact sheet. There is no fixed list of fields: Claude
records every fact the text states, one idea per fact, in the claimant's own terms, with the exact words
it came from and whether the claimant was unsure. The rules and worked examples are in
[system_prompt.md](src/lambdas/fact_extractor/system_prompt.md). Code then checks every quote against
the text and keeps any fact whose quote is not there under `unsupported`, out of the sheet. The result
is stored on the claim under `facts`:

- **EXTRACTED**: at least one fact stands. The claim goes on to coverage.
- **FLAGGED**: the model found text addressed to an AI. A person looks.
- **NEEDS_REVIEW**: the model gave no sheet, or no fact passed the quote check.

The coverage agent reads the fact sheet, writes the cause chain, reads the claim's PDS in the knowledge
bucket and names the cover, citing its lines; code checks every citation. The rules are in
[system_prompt.md](src/lambdas/coverage/system_prompt.md). The result is stored on the claim under
`coverage`: the clause, the reason, the cited lines, the cause chain, and for each damaged item whether
it is insured and claimed. The agent's full working goes to the evidence bucket under
`claims/<claim_id>/assessment/`, and `coverage.trace` points to it.

- **COVERED**: a cover was found. The claim goes on to the exclusions.
- **NO_COVER**: no cover fits. It waits for the decision stage, which is not built yet.
- **NEEDS_REVIEW**: the agent gave no answer, or its citations failed every retry.

The exclusions stage checks the cover's waiting period in code. Then TypeSafe's Jev scores, in one call,
whether each of the cover's own exclusions and each General Exclusion could apply to the claim, with the
same wording rules for every PDS. Why this design, and what else was tried, is in
[docs/exclusion-screening.md](docs/exclusion-screening.md). The result is stored under `exclusions`:
the waiting period's result, and every exclusion's score and band (LIKELY 0.7 and above, UNSURE 0.3 to
0.7, DISMISSED below 0.3). Jev's exact request and response go to the evidence bucket, and
`exclusions.trace` points to them. The claim becomes **EXCLUSIONS_SCREENED**. The exclusions agent,
which will read the LIKELY and UNSURE ones, is not built yet. If Jev cannot be reached or skips an
exclusion, the claim stays COVERED and ends in the exclusions dead-letter queue: it never moves on
unscreened.

## Layout

```
src/
├── lambdas/                  # Python code; Terraform zips each Lambda separately
│   ├── intake/               # intake Lambda
│   │   ├── handler.py        # entry point: S3 event → process.py
│   │   └── process.py        # the intake checks, evidence copy and table writes
│   ├── precheck/             # precheck Lambda
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # loads the evidence copy and policy, stores the result
│   │   ├── checks.py         # the checks and flags, pure code
│   │   └── pds_catalog.py    # known PDS versions and when each applies
│   ├── screen/               # injection screen Lambda
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # loads the claim text, runs both screens, stores the result
│   │   ├── checks.py         # code checks on the free text
│   │   └── llm.py            # the Claude call and its JSON reply
│   ├── fact_extractor/       # fact extractor Lambda
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # loads the claim text, asks for the sheet, checks it, stores it
│   │   ├── system_prompt.md  # the extraction rules and worked examples
│   │   ├── llm.py            # the message, the JSON schema and the Claude call
│   │   └── quotes.py         # the quote check, pure code
│   ├── coverage/             # coverage Lambda
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # runs the agent, stores the summary on the claim and the working in S3
│   │   ├── agent.py          # the agent loop and its tools
│   │   ├── system_prompt.md  # the coverage rules and worked examples
│   │   ├── chain.py          # the cause chain tool and its checks
│   │   ├── citations.py      # copies and checks every cited line, pure code
│   │   └── knowledge.py      # the read tool: files from the claim's PDS only
│   ├── exclusions/           # exclusions Lambda
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # loads the catalogue, runs the checks and the screen, stores the result
│   │   ├── checks.py         # the waiting period, pure code
│   │   └── screen.py         # the Jev request (version v5) and the bands
│   ├── exclusions_agent/     # exclusions agent Lambda
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # judges the exclusions Jev flagged, stores the verdicts and every call
│   │   ├── judge.py          # one condition per model call; code labels it and walks the groups
│   │   ├── judge_prompt.md   # the judge's prompt
│   │   └── verdict.py        # judges the exceptions and gives each exclusion its verdict
│   ├── worker/               # worker Lambda: the decision
│   │   ├── handler.py        # entry point: SQS message → decision.py
│   │   └── decision.py       # outcome, confidence and path, in code
│   ├── pds_bundler/          # PDS ingestion 1: a PDS's Markdown → its OKF bundle and catalogue
│   │   ├── handler.py        # entry point: S3 upload event → process.py
│   │   ├── process.py        # checks, describes, builds, publishes; records the PDS in the pds table
│   │   ├── products.py       # home or motor: its template, prompt and layout checks
│   │   ├── home.json         # the home layout: section folders and types, term aliases
│   │   ├── home_prompt.md    # asks the model for one description per concept
│   │   ├── descriptions.py   # that one model call, and the checks on its reply
│   │   ├── okf.py            # the bundle, copied verbatim from the PDS, and the check that proves it
│   │   ├── catalogue.py      # every exclusion and waiting period in a bundle, copied by code
│   │   └── publish.py        # the bundle checks and the write-once upload
│   ├── pds_conditions/       # PDS ingestion 2: each exclusion → its conditions
│   │   ├── handler.py        # entry point: SQS message → process.py
│   │   ├── process.py        # splits every exclusion, several at a time; publishes when all are clean
│   │   ├── split.py          # one exclusion per model call, and the code check on the split
│   │   └── split_prompt.md   # the splitter's prompt
│   ├── portal_signup/        # Cognito pre sign-up trigger: refuses any email not on @v2.ai
│   ├── audit/                # audit Lambda: one record per decided, routed or reviewed event
│   └── shared/               # copied into every Lambda's zip
│       ├── evidence.py       # reads the claim copy from the evidence bucket
│       ├── jev.py            # the Jev client, from the TypeSafe secret
│       ├── gateway.py        # the Claude client, from the gateway secret
│       ├── log.py            # one JSON log line per event
│       ├── usage.py          # counts the tokens each claim's model calls use
│       ├── text.py           # cleans free text before a model reads it
│       └── validation.py     # shape checks on the claim JSON
├── ui/                       # the claims portal: deployed behind CloudFront, or locally (scripts/ui.sh)
│   ├── claims_ui/            # read-only API (FastAPI) over the table, evidence, logs and queues
│   │   ├── auth.py           # who is calling: verified @v2.ai users only
│   │   ├── uploads.py        # signed upload links for a PDS or a claim, and their checks
│   │   ├── review.py         # an assessor's Agree or Override on a routed claim
│   │   ├── pdf.py            # a PDS's Markdown as a PDF
│   │   ├── system.py         # the developer view's steps, timings, costs and resource list
│   │   └── lambda_handler.py # the API in Lambda, behind API Gateway (Mangum)
│   └── web/                  # the page (React and Vite): sign-in, welcome, both views
│       └── public/architecture.svg  # the AWS diagram (source: docs/architecture.drawio)
└── infra/                    # Terraform root module: wires the modules together
    ├── main.tf               # builds the zips and calls the modules
    ├── variables.tf
    ├── outputs.tf
    ├── provider.tf
    ├── modules/              # one folder per AWS service
    │   ├── s3/               # inbox, evidence, knowledge, PDS sources and derived buckets
    │   ├── dynamodb/         # claims, policies, intake-log and pds tables
    │   ├── sqs/              # a queue per stage, and the failure queues
    │   ├── eventbridge_pipe/ # a table's stream → a queue, by status; used once per stage
    │   ├── auth/             # Cognito user pool (emailed codes, no passwords), SES sender, sign-up trigger
    │   ├── portal/           # CloudFront, the page's bucket, API Gateway (JWT) and the API Lambda
    │   └── lambda/
    │       ├── intake/       # intake Lambda, its S3 trigger and its IAM role
    │       ├── precheck/     # precheck Lambda, its SQS trigger and its IAM role
    │       ├── screen/       # screen Lambda, its SQS trigger, its IAM role and access to the API key
    │       ├── fact_extractor/ # the same, for the fact extractor
    │       ├── coverage/     # the same, for the coverage agent, with read access to the knowledge bucket
    │       ├── exclusions/   # the same, for the exclusion screen, with access to the TypeSafe key
    │       ├── exclusions_agent/ # the same, for the exclusions agent, reading each PDS's catalogue and conditions
    │       ├── pds_bundler/  # PDS ingestion 1: S3 trigger, writes the bundle and catalogue
    │       ├── pds_conditions/ # PDS ingestion 2: SQS trigger, writes the conditions
    │       └── worker/       # worker Lambda (the decision), its SQS trigger and its IAM role
    └── tenants/sushant/dev/  # entry point, tfvars and local state
scripts/
├── build_anthropic_layer.sh  # download the anthropic SDK for the model Lambdas' layer
├── build_portal_layer.sh     # download FastAPI, Mangum and the PDF libraries for the portal API's layer
├── seed_policies.py          # load a policy register into the policies table
├── exclusion_conditions.py   # split a few exclusions into conditions locally, with the Lambda's code
├── adopt_pds.py              # register a PDS published before ingestion existed (CLA-HOME-2024) as READY
├── pds_to_okf.py             # build or check a PDS's OKF bundle locally from a full config
├── ui.sh                     # start the claims portal locally
└── upload_claims.py          # upload claim folders: attachments first, claim JSON last
tests/                        # pytest suite against moto; makes no AWS calls
pds-corpus/                   # local copies of OKF bundles to upload; gitignored
```

Each module that runs something owns its IAM role, so its permissions sit next to the resources that use them.

## Prerequisites

Terraform 1.6 or later, Python 3.12, and the AWS CLI with credentials (`aws sts get-caller-identity` should work).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

## Run the tests

```bash
.venv/bin/python -m pytest
```

## Deploy

### 1. Store the two API keys in Secrets Manager

The model stages cannot run without two keys, and Terraform looks both secrets up by name, so
`terraform plan` fails until they exist. They are created by hand, never by Terraform, so the keys
never enter Terraform state or git. Create them in the region the stack runs in (ap-southeast-2).

| Secret name | Used by | JSON it holds | Where the values come from |
|---|---|---|---|
| `insurance-claims-workflow-dev/anthropic-gateway` | screen, fact extractor, coverage, exclusions agent, pds_bundler, pds_conditions | `{"api_key": "...", "base_url": "..."}` | The Claude gateway's API key and base URL, issued by V2 |
| `typesafe-jev` | exclusions (the Jev screen) | `{"insurance-claims-workflow-dev/typesafe-jev": "..."}` | A TypeSafe API key |

The gateway secret's name is `<project>-<env>/anthropic-gateway`. The Jev secret's name, and the
field holding its key, are set by the `jev_secret_name` and `jev_secret_field` variables; the
defaults are shown above.

**With the AWS CLI.** Each `read` waits for you to paste a value, so the key is never typed into a
command or saved in your shell history:

```bash
read -rsp "Gateway API key: " ANTHROPIC_API_KEY; echo; read -rp "Gateway base URL: " ANTHROPIC_BASE_URL; export ANTHROPIC_API_KEY ANTHROPIC_BASE_URL
```

```bash
aws secretsmanager create-secret --region ap-southeast-2 \
  --name insurance-claims-workflow-dev/anthropic-gateway \
  --secret-string "$(python3 -c 'import json, os; print(json.dumps({"api_key": os.environ["ANTHROPIC_API_KEY"], "base_url": os.environ["ANTHROPIC_BASE_URL"]}))')"
```

```bash
read -rsp "TypeSafe API key: " JEV_API_KEY; echo; export JEV_API_KEY
```

```bash
aws secretsmanager create-secret --region ap-southeast-2 \
  --name typesafe-jev \
  --secret-string "$(python3 -c 'import json, os; print(json.dumps({"insurance-claims-workflow-dev/typesafe-jev": os.environ["JEV_API_KEY"]}))')"
```

To change a key later, run the same command with `put-secret-value --secret-id <name>` in place of
`create-secret --name <name>`. A Lambda reads its secret once per cold start, so a new key is
picked up once its warm instances are replaced, or straight away after the next deploy.

**In the console.** Open Secrets Manager in ap-southeast-2 and choose **Store a new secret**:

1. Secret type: **Other type of secret**.
2. Under key/value pairs, add the keys from the table: `api_key` and `base_url` for the gateway,
   or the one key `insurance-claims-workflow-dev/typesafe-jev` for Jev. Keep the default
   encryption key (`aws/secretsmanager`).
3. Secret name: exactly as in the table.
4. Leave rotation off, and store it.

**Check the gateway key works,** and see which model ids it accepts. This sends one-token
messages through the gateway, so it costs a fraction of a cent:

```bash
AWS_REGION=ap-southeast-2 .venv/bin/python scripts/check_models.py
```

The claim stages use `au.anthropic.claude-sonnet-5` (the `anthropic_model_id` variable) and PDS
ingestion uses `au.anthropic.claude-opus-5` (`pds_model_id`); set either if your gateway names
them differently.

### 2. Choose the portal's sender address

The portal emails one-time sign-in codes through Amazon SES, from an address you own. Add it to
`src/infra/tenants/sushant/dev/dev.auto.tfvars` (or export `TF_VAR_portal_sender_email`):

```hcl
portal_sender_email = "you@example.com"
```

Applying sends that address a verification link from AWS. Click it, or no code can be sent.

### 3. Build the layers and the web page, then apply

Two layers carry third-party packages: the anthropic SDK for the model Lambdas, and FastAPI with
Mangum (and the PDF libraries) for the portal API. The web page is built into `src/ui/web/dist`, which Terraform uploads.

```bash
scripts/build_anthropic_layer.sh
scripts/build_portal_layer.sh
npm --prefix src/ui/web install && npm --prefix src/ui/web run build
```

```bash
cd src/infra/tenants/sushant/dev
terraform init
export TF_VAR_git_commit="$(git describe --always --dirty)"   # stamped on every audit record
terraform plan
terraform apply
terraform output -raw portal_url
```

Each Lambda's zip is built during plan from its own folder in `src/lambdas` plus `src/lambdas/shared`
(the portal API's from `src/ui/claims_ui`); only the layers need the scripts above. Rebuild the web
page before applying whenever it changes.

### 4. Let people receive sign-in codes (SES sandbox)

A new AWS account's SES is in the *sandbox*: it only delivers to addresses verified in SES. Until the
account has SES production access, verify each person who will sign in:

```bash
aws sesv2 create-email-identity --region ap-southeast-2 --email-identity colleague@v2.ai
```

They click the link AWS emails them, then they can sign in. For real use, request production access
once for the account (SES console → Account dashboard → Request production access); after that anyone
with a `@v2.ai` address can sign up without this step.

## Use it

From the repository root:

```bash
TF="terraform -chdir=src/infra/tenants/sushant/dev"

# 1. Load the policy register.
.venv/bin/python scripts/seed_policies.py --register path/to/policy-register.json --table "$($TF output -raw policies_table)"

# 2. Upload each PDS's Markdown, in the folder for its product, named by the pds_id the policies use.
#    Ingestion builds its bundle, catalogue and conditions; claims on it wait in precheck until it is READY.
aws s3 cp path/to/CLA-HOME-2027.md "s3://$($TF output -raw pds_sources_bucket)/home/CLA-HOME-2027.md"
aws dynamodb get-item --table-name "$($TF output -raw pds_table)" --key '{"pds_id": {"S": "CLA-HOME-2027"}}'

# 3. Upload claim folders (a folder of claim folders works too). expected.json is never uploaded.
.venv/bin/python scripts/upload_claims.py --bucket "$($TF output -raw inbox_bucket)" path/to/claims/

# 4. See what happened.
aws dynamodb scan --table-name "$($TF output -raw intake_log_table)"
aws dynamodb scan --table-name "$($TF output -raw claims_table)"
aws logs tail "/aws/lambda/insurance-claims-workflow-dev-intake" --follow
```

Add `--dry-run` to the upload script to see the upload order without uploading.

## How a PDS is ingested

Uploading `home/<pds_id>.md` to the PDS sources bucket starts two Lambdas, each testable on its own:

1. **pds_bundler** checks the Markdown is laid out as a home PDS (title, effective date, summary,
   sections 1 to 12, a `**Term** means` glossary), asks the model once for a one-sentence description of
   every concept (`home_prompt.md`), and builds the OKF bundle in code: the PDS text is copied line for
   line, with only links and a source footnote added, and a check proves it. The bundle goes to the
   knowledge bucket, the exclusion catalogue (built by code from the bundle) to the derived bucket, and
   the PDS becomes BUNDLED. A PDS that fails a check is FAILED with its problems; upload a fixed file to
   the same key to start again. Motor is refused until it has its own template.
2. **pds_conditions**, started by the pds table's stream, splits every exclusion into the groups,
   conditions and exceptions the exclusions agent judges, one model call each, several at a time. Each
   split is checked in code and saved as it arrives; when all are clean they are published as
   `conditions.json` and the PDS becomes READY.

The catalogue relies on the bundle's layout:

- each Insured Event file has frontmatter `type: "Insured Event"` and `x-claurich-clause`, with its
  exclusions under a `####` heading containing "Exclusion" and its waiting period under one containing
  "Waiting Period";
- each General Exclusion is its own file, with `type: "General Exclusion"`;
- defined terms are files with `type: "Defined Term"`, linked from the wording.

`scripts/pds_to_okf.py` builds or checks a bundle locally from a full config, and
`scripts/exclusion_conditions.py` splits a few exclusions locally; both run the Lambdas' code.
CLA-HOME-2024 was published before ingestion existed; `scripts/adopt_pds.py` registered it as READY.

## The claims portal

The portal is at `terraform output -raw portal_url` (CloudFront's `https://….cloudfront.net` address).

**Signing in.** There are no passwords. Enter a `@v2.ai` email, and the portal emails a one-time
code; typing it signs you in for the day. A first sign-in creates the account, and the code is what
proves the address is yours. Any other domain is refused twice: Cognito's pre sign-up trigger
(`src/lambdas/portal_signup`) won't create the account, and the API (`src/ui/claims_ui/auth.py`)
rejects any token whose verified email is not `@v2.ai`. API Gateway rejects requests with no valid
Cognito token before they reach the API at all.

**Choosing a view.** After signing in, choose Developer or Assessor; the top bar switches between
them. Every user has the same access: the views differ in detail, not in permissions.

**Uploading.** The home page has **Upload PDS** and **Upload claim**:

- *Upload PDS*: choose the Markdown file, Home or Motor, and the PDS id the policy register uses. It
  lands at `<product>/<pds_id>.md` in the PDS sources bucket, which starts ingestion; the PDS library
  below the claims shows it go from Building to Ready, or Failed with the reasons. An id that is
  already ingested is refused: a new version needs a new id. A Failed one can be uploaded again.
- *Upload claim*: choose the claim's folder (or its `claim-<id>.json` and attachments). The page
  checks every attachment the claim lists is there, sends the attachments and then the claim file to
  a new `portal/…` folder in the inbox, and shows intake's decision, with its reasons if refused.

The browser sends files straight to S3 with short-lived signed links from the API, each fixed to one
key and a size limit and tagged with who uploaded it. Those links are the only writes the portal can
make (see the `UploadPds` and `UploadClaims` statements in `src/infra/modules/portal`).

**PDS as a PDF.** *Open PDF* in the library, or the PDS button on a claim, opens the PDS in a new tab:
built on request (`src/ui/claims_ui/pdf.py`, ReportLab) from the exact Markdown version ingestion
recorded, with the sections as PDF bookmarks.

**How it is hosted.** CloudFront serves the built page from a private S3 bucket, and sends `/api/*`
to an API Gateway HTTP API with a Cognito JWT authorizer, in front of one Lambda running the FastAPI
app. Page and API share one HTTPS address. The inbox and PDS sources buckets accept browser uploads
(CORS) from the portal's address and, in dev, from `scripts/ui.sh`'s (`portal_local_origins`).

## Reviewing a claim (assessor view)

The assessor view's home shows the two business measures (auto-decision rate: claims the agent
decided alone, of all finished claims; agreement rate: reviews that agreed with the agent, of all
reviews), the claims by what they need (*Awaiting review*, *Finalised*, *In progress*, *Needs
attention*), and the PDS library. A claim's page puts the agent's recommendation, how confident it
is and why it came to an assessor at the top, then each step in plain words, the PDS clauses it
relied on (quoted), the documents received, the review, the letter and the audit record.

A routed claim can be:

- **Agreed**: the agent's outcome stands (agreeing with a rejection keeps it rejected); a comment
  is optional.
- **Overridden**: the assessor sets the outcome and writes the letter; a reason is required. The
  agent never runs on the claim again.

Either finalises the claim (`FINALISED`), in one conditional write that only succeeds if the claim
is still routed with the recommendation the assessor was shown (`src/ui/claims_ui/review.py`). The
reviewer is the signed-in user. **Challenge** (send the claim back to the agent with instructions)
is not built yet: its button is disabled and its test is skipped with that reason. Drafting and
sending the letter is not built yet either: letters wait as `pending`.

## The audit record

When a claim is decided, routed or finalised, the claims stream starts the **audit** Lambda
(`src/lambdas/audit`), which records the event once, in the case study's minimum-fields shape plus
the event and the final determination: the system version (commit, prompts fingerprint, model, the
PDS and its source's SHA-256), the documents with their SHA-256, the agent's determination and
reasoning with cited clauses, each tool call with a fingerprint of its result and its trace, the
routing decision, the assessor's review, and the letter's state.

Each record is stored twice: as JSON in the evidence bucket under `claims/<claim_id>/audit/`, locked
by Object Lock, and as an item in the audit table, for queries by claim, policyholder
(`by_policyholder`), day (`by_date`) and outcome (`by_outcome`). Writes are "only if new", no role
may update or delete audit items, and each item carries the SHA-256 of its locked copy. The
assessor view shows the record in words; the developer view shows it in full (*Audit records* tab).

## The developer view

Built for finding your way round the project, a level at a time: a glance, then a card, then the raw
data. Four pages down the side, and **⌘K** (Ctrl+K) to jump to any claim, step, resource or doc.

- **Start**: what this is in a sentence, the eight steps, and four live numbers: claims, a typical
  run (each step's median time, added up), cost per claim, and dead letters.
- **Map**: the steps as a flow. Click one for what it does, its Lambda, code, prompt, logs and dead
  letters (each linked to GitHub or the AWS console), and its typical time, tokens and cost. *AWS
  diagram* is the architecture (edit `docs/architecture.drawio`, export it to
  `src/ui/web/public/architecture.svg`); *Resources* lists everything the deployment tagged with its
  Project and Env, found live.
- **Claims**: every claim, and for one a trace of its steps (time, tokens, model and cost) above
  each stage's record.
- **Docs**: this README and `docs/`, bundled into the page when it is built.

**Tokens and cost.** The model stages (screen, facts, coverage, exclusion judge) store `usage` with
their result: the model and the input, output and cache tokens of every call
(`src/lambdas/shared/usage.py`). Jev's screen already stored its own. Cost uses `model_prices`
(US dollars per million tokens, by model id); left empty it uses Anthropic's list prices, so set
Bedrock's for your region. Claims processed before this was recorded show "not recorded". A gap of
more than 15 minutes before a step (longer than a Lambda can run) is a wait or a re-run: the trace
shows it as a break, and medians leave it out. Code links go to `repo_url`.

## See a claim's journey

The developer view's Claims page shows every claim and, for one claim, each stage's record in order: intake,
precheck, injection screen, facts, coverage, the Jev screen, the exclusions agent and the decision.
Fact ids are chips; hovering one lights the fact in the side panel. The exclusions agent card shows
each group's conditions and exceptions with their labels and cited facts, and "Load prompts" shows
the exact message each judgment was made from. Logs, evidence files and the raw item are tabs.

```bash
scripts/ui.sh   # then open http://127.0.0.1:5174
```

Locally there is no sign-in: it runs on your machine only (127.0.0.1), treats you as
`PORTAL_LOCAL_USER`, and reads the deployed dev stack with your AWS credentials. Its only writes are
the uploads you make from the page. The read API is `src/ui/claims_ui` (FastAPI); the page is `src/ui/web` (React and Vite).
For the sample claims it shows the answer key next to the decision; set `EXPECTED_DIR` to a
sample-data `claims` folder if yours is not next to this repository.

## Tearing down

The knowledge and derived buckets refuse deletes by policy. To remove one, first delete its bucket policy,
then empty and delete it.

Evidence objects are locked for `evidence_retention_days` (1 day in dev). The evidence bucket cannot be
deleted until every locked object's retention has passed, or until an administrator removes the objects
with governance bypass. Use `COMPLIANCE` mode only in production: nobody, including the root account,
can delete those objects early.
