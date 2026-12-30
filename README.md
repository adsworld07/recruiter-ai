

https://github.com/user-attachments/assets/993b2b8e-e261-4a43-b485-e1b40fb95990

# Recruiter AI

**An evidence-grounded AI hiring workspace that helps recruiters evaluate candidates, inspect supporting evidence and make
better-informed hiring decisions.**

Recruiter AI explores how agentic AI systems can support complex hiring workflows through evidence-grounded candidate
evaluation, structured workflows and human oversight. The model reads and quotes. Code checks every quote and applies the
rules. A recruiter decides.

<!-- demo:start -->
![Two-minute demo: a candidate's findings beside the résumé they quote](docs/demo/recruiter-ai-demo.jpg)
<!-- demo:end -->

**[Watch the 2:17-minute demo](https://github.com/adsworld07/recruiter-ai/raw/main/docs/demo/recruiter-ai-demo.mp4)** ·
[Step-by-step demo walkthrough](docs/demo/README.md)

The video downloads (7 MB, no sound). It was recorded in the running application, with invented people and live model calls.

**Python · FastAPI · PostgreSQL/pgvector · Redis · Gemini · Next.js · TypeScript · Chrome extension**

[Architecture](docs/ARCHITECTURE.md) · [Agent design](docs/AGENT_ARCHITECTURE.md) ·
[Evidence model](docs/EVIDENCE_MODEL.md) · [Reliability and safety](docs/RELIABILITY_AND_SAFETY.md) ·
[Tests and evaluation](docs/EVALUATION.md) · [Run it](#run-it-locally)

## The problem

Asking a model "is this person a good fit?" gives a confident answer that nobody can check. It may cite experience that
isn't in the résumé, treat something unmentioned as something missing, or be steered by a name, an age or a hidden line of
text. In hiring, those mistakes land on people.

The engineering question here is how much of that can be taken out of the model's hands. The answer this project tries:
let the model do language, and give verification, rules, state and permission to ordinary code.

## What it does

- **Creates a role from a conversation.** The model drafts requirements; the recruiter edits and confirms them.
- **Reads résumés in the background**, from uploads, a public job page, forwarded email or the extension. It also imports
  people from spreadsheets and Greenhouse.
- **Shows the evidence.** Each requirement is shown, partly shown, not established or contradicted, with the exact words.
- **Asks when it doesn't know.** A gap becomes one drafted question for a recruiter to approve, not a mark against someone.
- **Answers questions and compares people**, from what is on record.
- **Workflow support for the steps after that**: screening answers, interview scheduling and notes, interviewer feedback, a
  shortlist a client can review by link, and tracking an offer's status. It doesn't create offer letters.

| | |
|---|---|
| ![Candidates sorted into groups, without scores](docs/screenshots/role.png) | ![A drafted question waiting for the recruiter's approval](docs/screenshots/approval.png) |
| Groups, not scores | Nothing is sent before approval |

**Integrations.** Only Gemini has been used live here. The others are implemented against each provider's API, but have been
tested only against simulated replies, not with real accounts.

| Integration | What it does | In the local setup |
|---|---|---|
| Google Gemini | All language-model calls, by default | Needs your key |
| Email (Resend) | Sends approved messages; receives forwarded résumés | Off until you add a key: nothing is sent |
| Google Calendar, Microsoft 365 | Reads busy times; adds confirmed interviews | Simulated by a built-in calendar |
| Greenhouse | Imports candidates and résumés, read-only | Off until you connect an account |

## System architecture

```mermaid
flowchart LR
  W["Web app<br/>Next.js"] --> A["API<br/>FastAPI"]
  X["Chrome extension"] --> A
  A --> D[("PostgreSQL<br/>+ pgvector")]
  A --> Q[("Redis")]
  Q --> K["Worker<br/>ARQ"]
  K --> D
  A --> G["LLM gateway"]
  K --> G
  G --> M["Gemini"]
```

A modular monolith: the API and worker are one Python codebase and two processes. PostgreSQL holds all state, including job
state; the queue carries only ids, so losing Redis loses no candidate. Every language-model call passes one gateway
that enforces a schema, a time limit and a daily budget, and records the call without its text.
[Full architecture and data flow](docs/ARCHITECTURE.md)

## Agent architecture and execution flow

The assistant is a **controlled workflow with model calls inside it**. Code chooses each step; the model never picks its own
tools.

```mermaid
flowchart TB
  A["Extract text<br/>separate limited process"] --> B["Propose quotes"]
  B --> C["Find each quote<br/>in the source"]
  C --> D["Judge each requirement<br/>identity masked"]
  D --> E["Second reading<br/>of any negative must-have"]
  E --> F["Contracts, eligibility, group"]
  F --> G["Draft one question<br/>if a must-have is unclear"]
  F --> H["Recruiter decides"]
  G --> H
  classDef model fill:#dbeafe,stroke:#2563eb,color:#111
  classDef code fill:#f3f4f6,stroke:#6b7280,color:#111
  classDef person fill:#dcfce7,stroke:#16a34a,color:#111
  class B,D,E,G model
  class A,C,F code
  class H person
```

<sub>Blue: model. Grey: deterministic code. Green: a person.</sub>

Stages are saved one by one, so a crashed run resumes where it stopped. The chat works the same way: the model may name what
is being asked, typed Python functions fetch the answer from the recruiter's own workspace, and a sentence that says more
than the record is dropped. This is tool use with the choice constrained, **not provider function calling**.
[Stages, retries and boundaries](docs/AGENT_ARCHITECTURE.md)

## Evidence-grounded evaluation

- **Quotes are located, not trusted.** A quote must be found in the stored text, and is kept with its character positions.
  If it isn't found, it can't support anything ([`segmentation.py`](apps/api/src/recruiter_ai/intelligence/segmentation.py)).
- **Unknown is a result.** Silence never counts as a "no". Ruling someone out needs words that say so, twice.
- **No total score.** A total hides which requirement failed and lets a nice-to-have make up for a must-have.
- **Protected details are masked** by pattern before the model reads, and names and contacts before it judges
  ([`fairness.py`](apps/api/src/recruiter_ai/intelligence/fairness.py)).
- **The whole résumé is read, not retrieved chunks.** With top-k retrieval, a missed section looked like missing
  experience. The pgvector hybrid search is built and tested, but no screen uses it yet.

[Evidence model](docs/EVIDENCE_MODEL.md) · [Decision rules](docs/DECISION_MODEL.md)

## Human-in-the-loop decisions

| The model can | Only a recruiter can |
|---|---|
| Propose requirements, quotes and findings | Confirm requirements |
| Draft a question or a message | Approve its exact text and address |
| Explain a finding | Shortlist, hold or reject, with a reason |

Approval is recorded, and checked again just before sending. If the text or address has changed, nothing is sent. The one
automatic email, "application received", uses wording the recruiter approved for that role. A decision is stored beside the
model's read, never over it.

## Backend and frontend

**Backend.** Async FastAPI and SQLAlchemy, Pydantic models at every boundary, 59 Alembic migrations, repositories bound to one
workspace, and an ARQ worker with leases, bounded retries and recovery sweeps.

**Frontend.** Next.js App Router and React with typed API access through a same-origin proxy, so the session stays in an
HTTP-only cookie. Chat streams over server-sent events, and lists update while résumés are read.

**Extension.** A Manifest V3 popup with one permission, `storage`, and network access only to the app's own addresses. It is a
form that adds a person; it reads no web page.

| Path | What |
|---|---|
| [`apps/api/`](apps/api) | API and worker |
| [`apps/web/`](apps/web) | Recruiter app and public candidate pages |
| [`apps/extension/`](apps/extension) | Chrome extension |
| [`evals/`](evals) | Evaluation harnesses with small invented examples |
| [`infra/terraform/`](infra/terraform) | An example AWS design. Never applied |

## Reliability and security

- Files from strangers are parsed in a separate process with time, page, size and (on Linux) memory limits.
- Rows are committed before jobs are queued. Lost jobs are found again, and duplicates do nothing.
- Résumé text reaches the model labelled as data. More to the point, the model has no tool to misuse.
- Workspace isolation is enforced and tested in the application, not in the database.
- Personal data can be exported and erased, and logs hold no résumé text.

[Each safeguard with its tests, and what is missing](docs/RELIABILITY_AND_SAFETY.md)

## Tests and evaluation

Two separate questions: does the code work, and is the AI's judgment good?

### Software tests

3,204 API tests (972 of them against a real PostgreSQL), 914 web and 73 extension tests. No test calls a real model, so these
say nothing about the quality of the AI's judgment.

### AI evaluation

**These are not measurements of real-world hiring accuracy.** They come from the real model on the small synthetic datasets
in this repository, run on 29 December 2026. Every person is invented. An AI model drafted the expected answers ("draft
labels"), and no person has reviewed them.

| What was measured | Result |
|---|---|
| **Verified evidence quotes** that really are in the source, all runs | 302 of 302 |
| **Benchmark Lab:** outcome matches the draft label | 14/15 résumé only (a 16th read failed), 15/16 with interview |
| **Twin Lab:** outcome matches the draft label (6 cases, 3 runs each) | 11/18 |
| **Suitable candidates incorrectly ruled out**, both labs | 1 of 38 reads |

A quote being real doesn't mean it was read correctly: the one wrong rejection rests on a real quote.
[Method, intervals and every miss explained](docs/EVALUATION.md)

## Technology

| Area | Used |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 (async), Alembic, ARQ |
| Data | PostgreSQL 16 with pgvector, Redis 7, local disk or S3 |
| AI | Google Gemini (`gemini-3.5-flash-lite` by default) with JSON-schema output |
| Frontend | Next.js 16, React 19, TypeScript, plain CSS |
| Extension | Chrome Manifest V3, TypeScript, Vite |
| Quality | pytest, Vitest, Ruff, GitHub Actions, gitleaks, Docker Compose |

## Run it locally

You need Docker with Compose 2.20 or newer, and about 6 GB of memory for it.

```bash
git clone https://github.com/adsworld07/recruiter-ai.git && cd recruiter-ai
cp .env.example .env
# In .env, set SECRET_KEY to the output of: openssl rand -hex 32
docker compose up -d --build
docker compose exec api alembic upgrade head
```

Open <http://localhost:3000> and create a workspace, or load the sample data below. The worker logs errors about missing
tables until the last command has run.

Already running PostgreSQL on this machine? Set `POSTGRES_HOST_PORT=5442` in `.env` before starting, and use that port in the
sample-data command below. For Redis, set `REDIS_HOST_PORT=6380`. Docker may not warn you about the clash.

### Add a Gemini key

Drafting a role, reading résumés and the chat need your own Google Gemini key. Without one you can still sign in, browse
the sample data and record decisions.

1. [Create a key](https://aistudio.google.com/apikey). Google may charge for its use.
2. Put it in `.env` as `GEMINI_API_KEY=...`. Git ignores that file.
3. Run `docker compose up -d` again.

Résumé text is sent to Google. Use invented résumés unless your Gemini plan's terms suit personal data.

### Load the sample data

Invented workspaces, roles and a few hundred invented candidates, to show lists and decisions. They have no résumés or
evidence; for those, follow [Try it](#try-it). This runs outside Docker and needs [uv](https://docs.astral.sh/uv/). It
refuses any database that is not on your machine.

```bash
cd apps/api
uv sync --frozen --extra dev --python 3.12
APP_ENV=development \
DATABASE_URL=postgresql+asyncpg://recruiter_ai:recruiter_ai_dev_secret@127.0.0.1:5432/recruiter_ai \
  .venv/bin/python scripts/seed_demo.py
```

| Example login | Password | Sees |
|---|---|---|
| `recruiter@demo.example` | `demo-password-1` | A recruiter's workspace |
| `owner@demo.example` | `demo-password-1` | Also the staff dashboard at `/admin` |

These accounts exist only in a database you seed. Never seed one that others can reach.

### Try it

1. Choose **New role**, describe a backend engineer, and confirm the requirements.
2. Choose **Add candidates** and upload an invented résumé,
   [`BE-X001.pdf`](evals/benchmark/dataset/example/pdf/BE-X001.pdf). Reading takes under a minute.
3. Open the candidate to see the quotes, then **Ask the assistant**: "Who has on-call experience?"

Running without Docker, the tests, migrations and the extension: [local development](docs/LOCAL_DEVELOPMENT.md).

## Known limitations and next steps

| Limitation | Next step |
|---|---|
| Accuracy on real candidates is unknown | Labels from independent reviewers, and a held-out set |
| A real quote can still be misread | Measure how well the second reading works; try a stronger model for it |
| Vectors are stored but unused, and a failed embedding call fails the read | Make embedding optional; use hybrid search across people |
| No bias audit; masking is by pattern | Many more paired résumés, and an outside review |
| No automated browser test | Turn the demo path into an end-to-end test |
| Workspaces are separated in code only | PostgreSQL row-level security |
| Never deployed from this repository or load-tested. No tracing | OpenTelemetry and a load test |
| Email, calendars and Greenhouse tested only against simulated replies | Sandbox accounts |
| Scanned résumés aren't read | OCR, with the same quote checks |

One dependency advisory (Pillow, moderate) has no fix yet: [why it is accepted](docs/THIRD_PARTY_RISKS.md). Laws on automated
hiring tools and candidate data differ by country, and using this lawfully is for you to check.

## About this project

Built by **Aditya Bastawad** as an engineering project on evidence-grounded AI hiring workflows. It grew out of an earlier
private codebase by the same developer, so the Git history here starts with an import. AI coding tools were used extensively
throughout development. The reasoning behind the main choices is in the [decision records](docs/ADR), and the early plans,
including what changed, in [design history](docs/design-history/README.md).

Issues and questions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems
[privately](docs/SECURITY.md#reporting-a-vulnerability).

## Licence

Copyright (C) 2026 Aditya Bastawad. Licensed under the [GNU Affero General Public License, version 3 only](LICENSE)
(`AGPL-3.0-only`), with no warranty. If you change it and let people use your version over a network, you must offer them
its source. The licence gives no right to the Recruiter AI name or mark.

Fonts, logos and packages keep their own terms: see [third-party notices](THIRD_PARTY_NOTICES.md) and
[third-party services](docs/THIRD_PARTY_RISKS.md).

<sub>Codes such as `D30`, `G-18` or `F7` in comments name past design decisions and findings. That log is not public.</sub>
