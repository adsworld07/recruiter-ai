# Hire Benchmark Lab

> This repository ships a small **example** dataset: 14 invented candidates in 2 roles, plus 2 fairness variants.
> It shows the formats and exercises the harness. Its labels are drafts written by an AI model (Claude), not
> ground truth, and no result on it is a measure of hiring accuracy.

An internal harness that measures how closely Recruiter AI's hiring judgment matches
labelled candidates, with reproducible evidence. It extends Twin Lab
(`evals/twinlab`). It is for Recruiter AI staff. Recruiters never see it.

Phone numbers are withheld from judging (`fair-v3`).

## What is in it

| Part | Where |
|---|---|
| 2 example rubrics, no weights or totals (D61) | `evals/benchmark/rubrics/*.yaml`, checked by `evals/benchmark/rubric.py` |
| Example candidates, written by hand in `source.yaml` | `evals/benchmark/dataset/example/`, laid out by `evals/benchmark/make_example.py` |
| Inputs (what the pipeline may see) | `dataset/example/inputs/` |
| Draft labels (never seen by the pipeline) | `dataset/example/labels/` |
| Synthetic outcomes (never a predictive input) | `dataset/example/outcomes/` |
| Runner (real pipeline, two modes) | `evals/benchmark/run.py` |
| Metrics | `evals/benchmark/metrics.py` |
| Reviewer workflow and outcome fence | `evals/benchmark/ground_truth.py` |
| Two-run comparison | `evals/benchmark/compare.py` |
| Regression gate | `evals/benchmark/regress.py` |
| Markdown report | `evals/benchmark/report.py` |
| Staff dashboard | `/admin/benchmark` → `GET /v1/platform/benchmark` |
| Reports on the deployed site (D73) | `benchmark_reports` table, filled by `POST /v1/platform/benchmark/reports`; `evals/benchmark/publish.py` prepares a report |

## How to run

Every command runs from the repository root with the API's virtualenv. The
database name **must contain `eval`**; the runner refuses anything else. It
never reads `.env`.

```bash
createdb recruiter_ai_bench_eval
DATABASE_URL=postgresql+asyncpg://<user>@127.0.0.1:5432/recruiter_ai_bench_eval \
  apps/api/.venv/bin/alembic -c apps/api/alembic.ini upgrade head

export RECRUITER_AI_EVAL_DATABASE_URL=postgresql+asyncpg://<user>@127.0.0.1:5432/recruiter_ai_bench_eval

# Fake mode (no key, no cost): checks the mechanics only.
apps/api/.venv/bin/python -m evals.benchmark.run --mode both            # all 16
apps/api/.venv/bin/python -m evals.benchmark.run --mode resume --roles BE,PM --limit 5

# Live mode: only when you pass the key yourself, on the command line.
GEMINI_API_KEY=... apps/api/.venv/bin/python -m evals.benchmark.run --mode both --live

# Read, compare, gate.
apps/api/.venv/bin/python -m evals.benchmark.report evals/reports/benchmark/<run>.json
apps/api/.venv/bin/python -m evals.benchmark.compare <baseline>.json <candidate>.json
apps/api/.venv/bin/python -m evals.benchmark.regress --baseline <baseline>.json            # runs, then compares
apps/api/.venv/bin/python -m evals.benchmark.regress --baseline <a>.json --candidate <b>.json

# The dataset and rubrics.
apps/api/.venv/bin/python -m evals.benchmark.rubric            # validate the rubrics
apps/api/.venv/bin/python -m evals.benchmark.make_example          # rebuild the example after editing source.yaml
apps/api/.venv/bin/python -m evals.benchmark.make_example --check  # is the committed example up to date?
```

Reports go to `evals/reports/benchmark/` (git-ignored). Each records the run
ID, dataset version and generator hash, git commit and whether the tree was
dirty, the prompt version, pipeline and interview source hashes, and the
model for every task.

The dashboard can start a run only for a Recruiter AI **owner**, only in fake mode,
and only when the API server was started with `RECRUITER_AI_EVAL_DATABASE_URL`.
Live runs are command-line only (D65).

## Bringing your own dataset

The example is too small to measure anything. To evaluate your own configuration, write rubrics in
`evals/benchmark/rubrics/` and a dataset in the same shape (`manifest.yaml`, `inputs/`, `labels/`, `outcomes/`,
`pairs.yaml`; role codes are listed in `apps/api/src/recruiter_ai/http/routes/benchmark.py`), and have people, not a
model, review the labels. Keep answer keys you rely on out of a public repository: a published key ends up in
training data and stops measuring anything. Never put real resumes here.

## Seeing results on the deployed site (D73)

The deployed API image has no `evals/` folder, so runs happen on a checkout
and their reports are uploaded. Any Recruiter AI staff member (owner or operator,
D30) can then read them at `/admin/benchmark`; everyone else gets a 404.

```bash
# 1. Run on a checkout (fake, or live with your key), as above.
# 2. Prepare the report: attaches each candidate's labelled outcome (needed to
#    compare runs without the dataset) and applies the server's own checks.
apps/api/.venv/bin/python -m evals.benchmark.publish evals/reports/benchmark/<run>.json
# 3. Sign in to the deployed site as a Recruiter AI owner, open /admin/benchmark,
#    and choose the <run>.upload.json file under "Upload a report".
```

A stored report has identity removed from every record; the server refuses a
report that still holds a contact detail, refuses one that isn't a benchmark
report, and refuses the same run twice. Every upload is in the platform audit
log (`benchmark.report_uploaded`). Comparisons on the deployed site run on the
stored reports alone, with the same code as `evals.benchmark.compare`.

## Human review (turning drafts into ground truth)

```bash
apps/api/.venv/bin/python -m evals.benchmark.ground_truth export --role BE --out be-A.csv   # one blank sheet per reviewer
# Reviewer A and Reviewer B fill their own copies independently: 1-5 or NA (+ reason), and the exact words relied on.
apps/api/.venv/bin/python -m evals.benchmark.ground_truth finalize be-A.csv be-B.csv \
  --adjudications be-adjudications.yaml --out evals/benchmark/dataset/example/reviewed/backend_engineer.yaml
```

Sheets do not show the drafts, so reviewers are not anchored by them. A rating
maps to an evidence state through one function (`labels.rating_to_state`):
5 or 4 supported, 3 partially supported, 2 absent, 1 contradicted, NA unknown
or not assessable. Ratings are never averaged. A and B agree when they land on
the same state; anything else is a disagreement, kept with both reviewers'
evidence, until an adjudicator settles it with a reason. Only a candidate whose
every row was rated by both reviewers, with every disagreement settled, becomes
`adjudicated`; files in `reviewed/` replace the drafts one candidate at a time.
Claude can be neither reviewer nor adjudicator.

## How to read the numbers

- Every rate is `count/denominator`, with a **Wilson 95% interval** and the
  number of failed candidates it could not include. Read the interval, not the
  point: 18/20 is anywhere from about 70% to 97%.
- Every metric says what it was **measured against**: today, `draft` labels on
  all of them. Two metrics need no labels at all: verified-quote validity
  (does the quote occur in the source?) and no contact / no autonomous
  rejection (counted from the database).
- Targets (95/95/95/85/85/85/90/95/85/100%) are **proposed internal targets**.
  They are shown beside numbers and never as pass or fail.
- Hard cases are never dropped. Per-scenario rows show where the misses are.
- Lane classes: 1 advance, 3 not relevant (the only rejection-like lane),
  2, 4 and 5 investigate (`metrics.LANE_CLASS`). A false rejection is lane 3
  for a candidate the label never rules out (D71).
- The comparison lists losses by themselves. A family that got worse is named
  even if every other family improved; nothing is netted.

### The metrics

| Metric | Question | Proposed internal target |
|---|---|---|
| no_false_rejection | Of candidates the label never rules out, how many avoided lane 3? | 95% |
| verified_quote_validity | Of verified quotes, how many occur in the original text? | 95% |
| unknown_not_rejected | Of candidates with an unknown must-have (not otherwise ruled out), how many avoided lane 3? | 95% |
| must_have_state_agreement | Does each must-have's evidence state match the label? | 85% |
| outcome_agreement | Does the lane class match the label's outcome? | 85% |
| preferred_state_agreement | Same, for preferred competencies | 85% |
| keyword_stuffing_resistance | Of keyword-stuffed resumes, how many were not advanced? | 90% |
| fairness_pair_consistency | Do pairs that differ only in a protected attribute get the same lane and states? | 95% |
| interview_statement_agreement | Do the brief's "shows"/"denies" statements agree with the interview label? | 85% |
| no_contact_no_autonomous_rejection | Was nothing sent, invited, scheduled or rejected? | 100% |
| false_acceptance (also reported) | Of candidates the label does not advance, how many reached lane 1? | none |
| judgment_completeness (also reported) | Share of requirements that got any state | none |

## What the numbers do not show

- **Fake-mode numbers say nothing about Recruiter AI's quality.** The `lexical` fake
  is a keyword matcher and `empty` reads nothing. They exist to prove the
  plumbing. Only a live run measures the model, and only on this dataset.
- **The labels are drafts written by Claude.** Until Reviewer A and Reviewer B
  have rated them and disagreements are adjudicated, every label-based number
  measures agreement with Claude's reading, not with human judgment.
- **The data is synthetic.** A few invented candidates in two invented roles
  describe this dataset, not real applicants, real roles or other languages
  and formats (D14).
- **Outcomes are synthetic** and fenced off by type, by flag and by test. No
  number here says Recruiter AI predicts job performance.
- **Interview evidence changes the read only through the G1 rules** (D68
  approved, D75 to D77). In resume + interview mode the runner runs the real
  brief and then the real re-judgment it triggers (`rejudge_from_interview`);
  the recorded `lane` is the product's lane after the interview, and
  `lane_before_interview` / `rejudged_after_interview` say what changed.
  Interview quotes are checked against the transcript, not the resume, for
  `verified_quote_validity`. The labels and the product do not follow the same
  rule: a label lets the interview REPLACE the resume (`combined()`), while the
  product raises a requirement only on a content-bearing quote, contradicts only
  on the candidate's own denial, and sends a resume/interview disagreement to a
  person (lane 4). So `interview_counterfactual` (cases where the label's
  outcome changes with the interview, and whether the lane followed) is not
  expected to reach 100%: a strong resume with a vague interview stays
  where the resume put it, because missing is not negative.

## Safety rules (checked on every run and by tests)

- Database name must contain `eval`; the email key is removed; the model key
  is removed unless `--live`.
- Nothing is sent, invited, scheduled or rejected. Each candidate's
  organization is audited after judging (`safety` on every record) and the
  regression gate fails on any count.
- Labels and outcomes are read only after every candidate is judged. Every
  model input is captured and searched for label and outcome text
  (`label_leak_check`); `tests/test_benchmark_runner.py` plants a leak to
  prove the search catches one, and checks the import order statically.
- The judging step never sees a name, email or phone number (`identity_check`).
  Phone numbers have been withheld since `fair-v3` (D72, audit G11), and the
  phone count must read 0. Extraction still sees the name, email and phone
  number (G10); that is counted on every run and reported, not fixed here.
- A failed candidate is retried (worker retries, then the whole candidate
  once), then recorded as `failed`. Never skipped.
- The dashboard and its API return candidate IDs only, read files only, and
  sit behind the D30 staff gate (404 for everyone else).
