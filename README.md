# Recruiter AI

An open-source hiring workspace that reads each résumé against requirements you have confirmed, and shows the exact
words behind every finding.

There is no 0–100 score. The model finds quotes, code checks that each one really is in the résumé, rules sort people
into groups, and a recruiter makes every decision.

![A candidate's page: each requirement with the quote that supports it](docs/screenshots/candidate.png)

## What it does

- **Sets up a role in conversation.** Describe who you need; confirm the requirements it drafts.
- **Reads résumés** from uploads, spreadsheets, a public job page, forwarded email, Greenhouse, or the Chrome extension.
- **Explains itself.** Every requirement is shown as met, partly met, not shown or contradicted, with quotes.
- **Asks when it doesn't know.** Missing information becomes a question for the candidate, never a mark against them.
- **Answers questions** about a role's candidates from what has been read: "Who has on-call experience?"
- **Runs the rest of the process.** Screening questions, interview scheduling and feedback, client shortlists, offers.
- **Contacts nobody by itself.** Each email is a draft until a recruiter approves its exact text and address.

| | |
|---|---|
| ![A role's candidates, sorted into groups](docs/screenshots/role.png) | ![Asking a question about the candidates of a role](docs/screenshots/chat.png) |

The screenshots show invented people. The app calls its assistant "your Twin".

## Try it

You need Docker with Compose 2.20 or newer, and about 6 GB of memory for it.

```bash
cp .env.example .env
# In .env, set SECRET_KEY to the output of: openssl rand -hex 32
docker compose up -d --build
docker compose exec api alembic upgrade head
```

Open <http://localhost:3000> and create a workspace, or load the sample data below. The worker logs errors about missing
tables until the last command has run. If port 5432 is taken, set `POSTGRES_HOST_PORT` in `.env`.

### Add a Gemini key

Drafting a role, reading résumés and the chat need your own Google Gemini key. Without one you can still sign in, browse
the sample data and record decisions.

1. [Create a key](https://aistudio.google.com/apikey). Google may charge for its use.
2. Put it in `.env` as `GEMINI_API_KEY=...`. Git ignores that file.
3. Run `docker compose up -d` again.

Résumé text is sent to Google. Use invented résumés unless your Gemini plan's terms suit personal data.

### Load the sample data

Invented workspaces, roles and a few hundred invented candidates. This runs outside Docker and needs
[uv](https://docs.astral.sh/uv/). It refuses any database that is not on your machine.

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

### A five-minute demo

1. Sign in as `recruiter@demo.example` and look at **Home** and a role's **Candidates**. The sample people have groups and
   decisions, but no résumé files.
2. With a Gemini key, choose **New role**, describe a backend engineer, and confirm the requirements.
3. Open the role, choose **Add candidates**, and upload the invented résumés in
   [`evals/benchmark/dataset/example/pdf/`](evals/benchmark/dataset/example/pdf): one backend engineer, one product
   manager. Reading takes under a minute. Only the engineer should come out as a strong match.
4. Open a candidate: each finding shows its quote. Then choose **Ask your Twin** and try "Who has on-call experience?"

## How it is built

```mermaid
flowchart LR
  W["Web app<br/>Next.js 16, React 19"] --> A["API<br/>FastAPI, Python 3.12"]
  X["Chrome extension<br/>Manifest V3"] --> A
  A --> D[("PostgreSQL 16<br/>pgvector")]
  A --> Q[("Redis 7")] --> K["Worker<br/>ARQ"]
  K --> D
  K --> G["Gemini"]
  A --> G
```

| Path | What |
|---|---|
| [`apps/api/`](apps/api) | API and background worker |
| [`apps/web/`](apps/web) | Recruiter app and public candidate pages |
| [`apps/extension/`](apps/extension) | A toolbar form for adding a person. It reads no web page |
| [`evals/`](evals) | Harnesses that measure the AI's judgment, with small invented examples |
| [`infra/terraform/`](infra/terraform) | An example AWS design. It has never been applied |
| [`docs/`](docs) | Architecture, principles and setup |

The engineering worth a look:

- **Quotes are verified, not trusted.** A quote that is not in the résumé word for word is dropped
  ([`verifier.py`](apps/api/src/recruiter_ai/intelligence/verifier.py)).
- **Rules, not the model, decide who is eligible**
  ([`eligibility.py`](apps/api/src/recruiter_ai/intelligence/eligibility.py)). A negative on a must-have gets a second,
  independent reading first.
- **Protected characteristics, names and contact details are masked** before the model judges anyone
  ([`fairness.py`](apps/api/src/recruiter_ai/intelligence/fairness.py)).
- **Résumés are opened in a separate, limited process**, so a hostile file cannot stop the worker
  ([`file_reader.py`](apps/api/src/recruiter_ai/intelligence/file_reader.py)).
- **Work survives crashes.** Jobs are queued after the commit, retried, and found again when lost.
- **Erasure is checked.** A nightly job looks for anything left about people who were erased.

More: [architecture](docs/ARCHITECTURE.md) · [principles](docs/PRODUCT_PRINCIPLES.md) ·
[evidence](docs/EVIDENCE_MODEL.md) · [decisions](docs/DECISION_MODEL.md) · [security](docs/SECURITY.md)

## Tests

The API's tests need PostgreSQL with pgvector and Redis, and **empty the database they are given**; the
[setup guide](docs/LOCAL_DEVELOPMENT.md#tests) shows how to give them their own. They need no API key.

```bash
(cd apps/api && .venv/bin/python -m pytest -q)
(cd apps/web && npm ci && npm run build && npm run typecheck && npm test)
(cd apps/extension && npm ci && npm run typecheck && npm test)
```

The same guide covers running without Docker, migrations, the extension and the optional email and calendar services.

## Known limitations

- **Accuracy is unproven.** It has been measured only on invented résumés, against labels an AI model drafted. That set is
  not here; the examples in `evals/` show the format and measure nothing. Do not rely on it alone to decide about people.
- Scanned résumés are not read (there is no OCR); they go to the recruiter unread.
- Email, calendars and Greenhouse have been tested against recorded or simulated responses, not live accounts.
- Gemini is the only AI provider that can be switched on.
- Workspaces are kept apart by the application, not by database row-level security.
- One known dependency advisory (Pillow, moderate) has no fix yet; [why it does not apply](docs/THIRD_PARTY_RISKS.md).
- Laws on automated hiring tools and candidates' data differ by country. Whether your use is lawful is for you to check.

## Contributing

Bug reports and questions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), and report security problems
[privately](docs/SECURITY.md#reporting-a-vulnerability).

## Licence

Copyright (C) 2026 Aditya Bastawad. Licensed under the [GNU Affero General Public License, version 3 only](LICENSE)
(`AGPL-3.0-only`), with no warranty. If you change it and let people use your version over a network, you must offer them
its source. The licence gives no right to the Recruiter AI name or mark.

Fonts, logos and packages keep their own terms: see [third-party notices](THIRD_PARTY_NOTICES.md) and
[third-party services](docs/THIRD_PARTY_RISKS.md).

Created by Aditya Bastawad.

<sub>Codes such as `D30`, `G-18` or `F7` in comments name past design decisions and findings. That log is not public.</sub>
