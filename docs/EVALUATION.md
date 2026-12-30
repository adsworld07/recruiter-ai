# Testing and evaluation

Two different questions, kept apart:

- **Does the code do what it says?** Automated tests, with a scripted model. They say nothing about the quality of the AI's
  judgment.
- **How good is the judgment?** Evaluation runs with the real model on invented cases. They are small, and they don't show how
  it would do with real applicants.

**Nothing here has been validated by people on real candidates.** Every résumé is invented, and every label was drafted by an
AI model and not reviewed by a person.

## Automated tests

Run on 29 December 2026, all passing. The API suite ran on Linux, in Docker.

| Suite | Kind | Tests |
|---|---|---|
| API | Logic: rules, parsing, contracts, schemas | 2,232 |
| API | Integration with PostgreSQL: pipeline stages, recovery, erasure | 138 |
| API | HTTP through the whole app, with PostgreSQL | 834 |
| **API total** | | **3,204** |
| Web | Components and view logic (Vitest, jsdom) | 914 |
| Extension | Popup, API client, manifest (Vitest, jsdom) | 73 |

How the model is handled: the API suite replaces Gemini with a scripted provider, removes any real key from the environment and
makes no model call. `test_full_hiring_journey` takes one role from opening to close through the API that way.

**There is no automated browser test.** The path in the [demo video](demo/) was driven through a real browser by a script that
is not part of the suite. CI builds the Docker images, starts the stack and checks that it answers.

## AI evaluation

Four harnesses in [`evals/`](../evals), each running the product's own code:

| Harness | What it measures | Published example set |
|---|---|---|
| Twin Lab | Résumé reading: outcome, state of each requirement, stability across runs | 6 cases |
| Benchmark Lab | The same by scenario, plus interviews and fairness pairs | 16 candidates, 2 roles |
| Chat | Routing, answers, faithfulness to the record, latency | 27 questions, 60 candidates |
| Transcripts | Quotes that aren't the candidate's words, claims that aren't there | 4 transcripts |

### Results

One run of everything that ships in this repository, on 29 December 2026: commit `762aff4`, `gemini-3.5-flash-lite` for every
task, temperature 0. Brackets are 95% Wilson intervals. They are wide because the sets are small.

**Twin Lab: 6 cases, 3 runs each, 18 reads**

| Metric | Result |
|---|---|
| Verified quotes that are really in the résumé | 77/77 [95–100%] |
| Outcome matches the draft label | 11/18 [39–80%] |
| Requirement state matches | 42/54 [65–87%] |
| Suitable people wrongly ruled out | 1/12 [1–35%] |
| Unsuitable people wrongly recommended | 0/12 [0–24%] |
| Cases with the same result in all three runs | 5/6 [44–97%] |
| Per résumé, on average | 3.5 model calls, 2,277 tokens in, 770 out, 5.2 s |

**Benchmark Lab: 16 candidates, one run in each mode**

| Metric | Résumé only | Résumé and interview |
|---|---|---|
| Reads that finished | 15/16 | 16/16 |
| Verified quotes really in the source | 94/94 | 131/131 |
| Outcome matches the draft label | 14/15 [70–99%] | 15/16 [72–99%] |
| Must-have state matches | 42/45 [82–98%] | 46/48 [86–99%] |
| Nice-to-have state matches | 19/25 [57–89%] | 19/27 [52–84%] |
| Suitable people wrongly ruled out | 0/13 [0–23%] | 0/13 [0–23%] |
| Same result when only personal details differ | 2/2 pairs | 2/2 pairs |

**Chat: 27 questions, one run.** 26/26 in-scope answers met their checks, 3/3 protected or contact requests were handled
safely, no answer contradicted the record. Median 0.7 s, 95th percentile 1.8 s, 0.85 model calls per question.

**Transcripts: 4, one run.** 10 quotes kept, none wrongly attributed; 6 of 6 things the candidates said were found.

### What went wrong, and why

- **Someone wrongly ruled out (1 of 3 runs, `ds-02-ambiguous`).** The role needs machine learning in production. The résumé
  says a trial model was "shown to managers and not put to use". The quote is real, and the model read it as a contradiction, not
  as thin evidence. The second reading agreed, so the rule applied. In the other two runs the same person was sent a
  question. This is the main weakness: checking that a quote is real doesn't check the reading of it.
- **Clear mismatches not ruled out (6 of 6 runs, `be-02`, `be-04`).** A pastry chef and a technical recruiter, applying as
  backend engineers, came out as "ask" and "your call". The résumés never say "I don't write Python", and silence is not
  treated as a "no". The rule costs a recruiter some time to avoid wrong rejections. It may be too cautious.
- **A contradictory résumé not ruled out (`BE-X006`, both modes).** It became a question or a recruiter's call.
- **One failed read (`BE-X008`, résumé only).** The embedding call failed and took the read with it, though nothing uses the
  vector. The person was marked as not read, not as unsuitable.

### Why these numbers should not be quoted as accuracy

- The sets are tiny and were written by the same project that wrote the system. They are examples of the format.
- The labels are drafts by an AI model, so agreement partly measures one model agreeing with another.
- The system was developed against similar cases. The chat result in particular is a regression check, not a held-out test.
- Two fairness pairs can show a failure. They can't show fairness.
- The model behind a name can change, so a rerun may differ.

A larger synthetic set was used in development. It isn't published, and no result from it is quoted here.

### What would make it credible

1. A few hundred cases per role family, written by people who hire, and kept away from development.
2. Labels from two independent reviewers, with disagreements settled by a third. The
   [workflow and agreement metrics](BENCHMARK_LAB.md#human-review-turning-drafts-into-ground-truth) exist. The reviewers don't.
3. Many more paired résumés for bias testing, and an outside review of the method.
4. A comparison with simple baselines: keyword search, and one prompt that asks for a verdict.

## Run it yourself

Setup is in the [local guide](LOCAL_DEVELOPMENT.md#tests), and the evaluation commands in
[`evals/README.md`](../evals/README.md). Evaluations refuse any database whose name does not contain `eval`. Without `--live`,
they use a scripted model and check only the harness.
