# Architecture

A modular monolith: one FastAPI service, one background worker from the same code, one Next.js app, one PostgreSQL
database. It stays that way until load or team size asks for something else
([ADR 0001](ADR/0001-modular-monolith.md)).

```mermaid
flowchart LR
  subgraph Clients
    W["Web app<br/>Next.js"]
    X["Chrome extension"]
    P["Candidate pages<br/>jobs, screening, booking"]
  end
  W & X & P --> A["API<br/>FastAPI"]
  A --> DB[("PostgreSQL<br/>+ pgvector")]
  A --> R[("Redis")]
  R --> K["Worker<br/>ARQ"]
  K --> DB
  A & K --> G["LLM gateway"] --> M["Gemini"]
  A & K --> F[("Files<br/>disk or S3")]
  K --> E["Email, calendars"]
```

## Stack

| Layer | Choice |
|---|---|
| Web | Next.js 16, React 19, TypeScript, plain CSS with shared design tokens |
| API and worker | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic |
| Data | PostgreSQL 16 with pgvector; Redis 7 for the job queue and rate limits |
| Files | Local disk in development, any S3-compatible store otherwise |
| AI | Google Gemini through one gateway. Adapters for Anthropic and OpenAI exist, but no setting enables them |
| Extension | Chrome Manifest V3, TypeScript, Vite |

## The API package

`apps/api/src/recruiter_ai/`:

| Package | What it owns |
|---|---|
| `http/` | Routes, sign-in, errors. No business rules |
| `domain/` | Roles, candidates, interviews, messages, erasure; the models and the repositories that scope every query |
| `twin/` | The candidate pipeline (`runtime.py`) and the chat on a role (`search_room/`) |
| `intelligence/` | Reading files, checking quotes, eligibility, fairness masking, interview evidence |
| `llm/` | The only way to a model: schemas, retries, daily limits, call records |
| `policy/`, `tools/` | An allow-list for actions the Twin could take by itself. Nothing calls it yet: people take the actions |
| `sourcing/` | Spreadsheet and Greenhouse imports, job feeds, invitations, people from earlier roles |
| `communication/`, `calendar/` | Email and calendar events |
| `platform/` | The staff dashboard and its measurements |
| `infra/` | Settings, database, queue, storage, tokens, rate limits |

## How a résumé is read

```mermaid
flowchart LR
  A["Résumé"] --> B["Text extracted<br/>in a separate process"] --> C["Model proposes quotes<br/>per requirement"]
  C --> D{"Quote found<br/>word for word?"}
  D -- no --> X["Dropped"]
  D -- yes --> E["Model judges each requirement<br/>names and contacts masked"]
  E --> F["Second reading of any<br/>negative must-have"] --> G["Rules decide eligibility<br/>and the lane"] --> H["Recruiter decides"]
```

Each run is stored with its steps, evidence and the versions of the requirements, prompts and models it used. Changing a
requirement creates a new version; old judgments keep the version they were made against.

## Rules the code keeps

- **Every row belongs to a workspace**, and every query is filtered by it in the repository layer. There is no database
  row-level security.
- **The database is written before the queue.** Jobs are queued only after the commit, and lost ones are found again.
- **Outgoing messages need a recorded approval** of the exact text and address. The send step checks it again.
- **No total score.** Judgments are per requirement; lanes come from rules
  ([ADR 0005](ADR/0005-eligibility-before-fit.md), [decision model](DECISION_MODEL.md)).
- **No switch turns the evidence checks off** ([ADR 0009](ADR/0009-separate-tree-no-intel-flags.md)).
