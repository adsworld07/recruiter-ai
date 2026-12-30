# System architecture

One FastAPI service, one background worker built from the same code, one Next.js app, one Chrome extension, one
PostgreSQL database and one Redis. It is a modular monolith on purpose ([ADR 0001](ADR/0001-modular-monolith.md)): the
hard problems here are correctness and evidence, and splitting services would not make either easier.

```mermaid
flowchart TB
  subgraph Clients
    W["Web app<br/>Next.js 16, React 19"]
    P["Candidate pages<br/>job, screening, booking"]
    X["Chrome extension<br/>Manifest V3 popup"]
  end
  subgraph Server["One Python codebase, two processes"]
    A["API<br/>FastAPI"]
    K["Worker<br/>ARQ"]
    G["LLM gateway<br/>schemas, limits, call ledger"]
  end
  D[("PostgreSQL 16<br/>+ pgvector")]
  R[("Redis 7<br/>queue, rate limits, heartbeat")]
  F[("Résumé files<br/>disk or S3")]
  W -- "/api proxy, session cookie, SSE" --> A
  P -- "signed links" --> A
  X -- "bearer token" --> A
  A -- "1. commit" --> D
  A -- "2. enqueue" --> R
  R --> K
  K --> D
  A --> F
  K --> F
  A --> G
  K --> G
  G --> M["Gemini"]
  K -- "approved messages only" --> E["Email, calendar"]
```

## Components

| Component | Responsibility | Where |
|---|---|---|
| Web app | Recruiter workspace, public job and candidate pages, staff dashboard. TypeScript, plain CSS | [`apps/web`](../apps/web) |
| API | Authentication, validation, workspace scoping, short model calls (role drafting, chat) | [`http/`](../apps/api/src/recruiter_ai/http) |
| Worker | Everything slow or repeatable: reading résumés, sending approved email, calendar sync, recovery, retention | [`worker.py`](../apps/api/src/recruiter_ai/worker.py) |
| LLM gateway | The only route to a language model. Embeddings have a small gateway of their own | [`llm/gateway.py`](../apps/api/src/recruiter_ai/llm/gateway.py) |
| PostgreSQL | Source of truth for everything, including job state | [`alembic/versions`](../apps/api/alembic/versions) (59 migrations) |
| Redis | Queue, rate-limit counters, worker heartbeat. Losing it loses no business data | |
| Extension | A form that adds a person and a résumé to a role. No content script: it reads no web page | [`apps/extension`](../apps/extension) |

Inside `apps/api/src/recruiter_ai/`:

| Package | What it owns |
|---|---|
| `domain/` | Models, workspace-scoped repositories, business rules, erasure |
| `twin/` | The résumé pipeline (`runtime.py`) and the chat (`search_room/`) |
| `intelligence/` | File reading, quote verification, eligibility rules, masking, interview evidence |
| `agents/` | Lane rules, the recruiter-facing note, screening-question planning |
| `sourcing/` | Spreadsheet and Greenhouse import, job feeds, finding people from earlier roles |
| `communication/`, `calendar/` | Email and calendar events |
| `infra/` | Settings, database, storage, tokens, rate limits, embeddings and search |
| `policy/`, `tools/` | An allow-list for actions the assistant could take alone. **Nothing calls it**: people take the actions |

## Data flow: from a PDF to a finding

```mermaid
sequenceDiagram
  actor Rec as Recruiter
  participant A as API
  participant D as PostgreSQL
  participant Q as Redis
  participant K as Worker
  participant G as Gemini
  Rec->>A: Upload résumé
  A->>A: Check size and real file type
  A->>D: Candidate, application, job (commit)
  A->>Q: Enqueue job id
  Q->>K: Deliver (at least once)
  K->>D: Claim the job, take a 180 s lease
  K->>K: Extract text in a separate limited process
  K->>G: Propose quotes per requirement
  K->>K: Find each quote in the text, store offsets
  K->>G: Judge each requirement on masked text
  K->>K: Contracts, eligibility, lane
  K->>D: Evidence, judgments, decision, timeline
  Rec->>A: Poll status, open candidate
```

The stages are described in [AGENT_ARCHITECTURE.md](AGENT_ARCHITECTURE.md).

## How the parts talk

- **Browser to API.** Same origin: Next.js rewrites `/api/*` to FastAPI, so the session is an HTTP-only cookie. Lists poll
  while someone is being read. Chat uses server-sent events.
- **Extension to API.** A one-hour bearer token with a rotating refresh token. It uses the same endpoints and checks.
- **API to worker.** The row is committed before the job is queued. If queueing fails or Redis is emptied, a sweep every 15
  seconds finds the row and queues it again.
- **Worker state** lives in PostgreSQL, not in Redis. The queue carries only an id.

## Storage and search

- Every business row has an `organization_id`. The repository layer adds it to every query. There is **no** database
  row-level security.
- Evidence, decisions and requirements are versioned: a changed requirement makes a new version, and earlier judgments
  keep the version they were made against.
- **Full-text search** (PostgreSQL `tsvector`) is used in the product, to find people from earlier roles
  ([`rediscovery.py`](../apps/api/src/recruiter_ai/sourcing/rediscovery.py)).
- **Vector search** is built but not used by any screen. Résumé chunks are embedded when they are read, and cosine, keyword
  and hybrid (reciprocal rank fusion) queries exist with tests, in
  [`infra/hybrid_search.py`](../apps/api/src/recruiter_ai/infra/hybrid_search.py). Evaluation reads the whole résumé
  instead. [Why](EVIDENCE_MODEL.md#why-the-whole-résumé-and-not-top-k-retrieval).

## Decisions and their costs

| Decision | Why | Cost |
|---|---|---|
| Fixed pipeline, not a free-running agent loop | Each stage can be saved, retried, tested and explained | A new kind of step means new code |
| Job state in PostgreSQL, queue in Redis | A lost queue cannot lose a candidate | A lease and recovery sweep to maintain |
| Whole résumé in the prompt | A missing chunk looks exactly like missing experience | More tokens per call |
| No total score | A total hides which requirement failed ([ADR 0005](ADR/0005-eligibility-before-fit.md)) | Harder to sort a long list |
| Isolation in the repository layer | One place, easy to test | A query that skips it is not stopped by the database |

Earlier plans are in [design-history](design-history/README.md), decisions in [ADR](ADR).
