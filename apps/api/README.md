# Recruiter AI API

FastAPI API and ARQ worker. Python 3.12, PostgreSQL 16 with pgvector, Redis.
Setup, tests and sample data: [`docs/LOCAL_DEVELOPMENT.md`](../../docs/LOCAL_DEVELOPMENT.md).

| Path | What |
|---|---|
| `src/recruiter_ai/http` | Routes and request dependencies |
| `src/recruiter_ai/domain` | Business rules and models |
| `src/recruiter_ai/intelligence` | Reading, evidence, verification, eligibility |
| `src/recruiter_ai/twin` | The assistant runtime and Search Room |
| `src/recruiter_ai/worker.py` | Background jobs |
| `alembic/` | Migrations |
