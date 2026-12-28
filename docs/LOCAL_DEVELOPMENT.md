# Local development

Two ways to run Recruiter AI: Docker Compose, or directly on your machine. Both use the same ports: web 3000, API 8000.

## Prerequisites

| | Docker | Without Docker |
|---|---|---|
| Docker with Compose 2.20+ | yes | |
| Python 3.12 and [uv](https://docs.astral.sh/uv/) | for sample data and tests | yes |
| Node.js 24 | for the extension and tests | yes |
| PostgreSQL 16 with [pgvector](https://github.com/pgvector/pgvector) | included | yes |
| Redis 7 | included | yes |
| Google Chrome | for the extension | for the extension |

## External services

None is needed to start the app, sign in, browse sample data or run the tests.

| Service | Variable | Without it |
|---|---|---|
| Google Gemini ([get a key](https://aistudio.google.com/apikey)) | `GEMINI_API_KEY` | Drafting a role's requirements, reading résumés, search and chat do not work; they say the AI service is not available. Google may charge for use |
| Resend | `RESEND_API_KEY`, `FROM_EMAIL` | No email is sent. Email confirmation is not asked for in development |
| Resend inbound | `INBOUND_DOMAIN`, `RESEND_WEBHOOK_SECRET` | Roles have no address for forwarded résumés |
| Google Calendar, Microsoft 365 | `GOOGLE_OAUTH_*`, `MICROSOFT_OAUTH_*`, `CALENDAR_TOKEN_KEY` | Interview times are offered by hand. `CALENDAR_PROVIDER_MODE=fake` gives an in-memory calendar |
| S3 or MinIO | `STORAGE_BACKEND=s3`, `STORAGE_S3_*` | Files are kept on the local disk |

## Option A: Docker Compose

```bash
cp .env.example .env
# In .env, set SECRET_KEY to the output of: openssl rand -hex 32
docker compose up -d --build
docker compose exec api alembic upgrade head
curl http://localhost:8000/readyz          # "ready" once the worker has started
```

If ports 5432 or 6379 are taken, set `POSTGRES_HOST_PORT` and `REDIS_HOST_PORT` in `.env`.
A PostgreSQL already running on your machine usually holds 5432.
Logs: `docker compose logs -f api worker`. Stop: `docker compose down`. **Erase all local data:** `docker compose down -v`.

## Option B: without Docker

Start PostgreSQL and Redis, then create the database. The role is a superuser because the migrations create extensions
and the tests need it. Use it on your own machine only.

```bash
createuser --superuser recruiter_ai
createdb -O recruiter_ai recruiter_ai
```

API:

```bash
cd apps/api
uv sync --frozen --extra dev --python 3.12
cp .env.example .env                       # set SECRET_KEY as above
.venv/bin/alembic upgrade head
.venv/bin/uvicorn recruiter_ai.main:app --reload --port 8000
```

Worker, in a second terminal:

```bash
cd apps/api
.venv/bin/python -m arq recruiter_ai.worker.WorkerSettings --watch src
```

Web app, in a third:

```bash
cd apps/web
npm ci
npm run dev                                # http://localhost:3000
```

If your PostgreSQL asks for a password, put it in `DATABASE_URL`: `postgresql+asyncpg://recruiter_ai:PASSWORD@127.0.0.1:5432/recruiter_ai`.

## Sample data

Four invented workspaces with roles and a few hundred invented candidates. It refuses any database that is not on this machine.

```bash
cd apps/api
.venv/bin/python scripts/seed_demo.py
```

With Docker, run `uv sync` as in option B, then point it at the container (use your `POSTGRES_HOST_PORT` if you changed it):
`APP_ENV=development DATABASE_URL=postgresql+asyncpg://recruiter_ai:recruiter_ai_dev_secret@127.0.0.1:5432/recruiter_ai .venv/bin/python scripts/seed_demo.py`

| Login | Password | Sees |
|---|---|---|
| `recruiter@demo.example` | `demo-password-1` | A recruiter's workspace |
| `owner@demo.example` | `demo-password-1` | Also the staff dashboard at `/admin` |

The sample candidates show lists, lanes and decisions; they carry no résumé file or evidence. For real readings, add a
Gemini key and upload the synthetic résumés in `evals/benchmark/dataset/example/pdf/`.

To make your own account staff: `.venv/bin/python -m recruiter_ai.platform.cli --help`.

## Migrations

```bash
cd apps/api
.venv/bin/alembic upgrade head             # apply
.venv/bin/alembic current                  # where this database is
.venv/bin/alembic revision -m "what it does"
```

## Chrome extension

```bash
cd apps/extension
npm ci
npm run build:local                        # writes dist/
```

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose `apps/extension/dist`.
3. Click the Recruiter AI icon in the toolbar and sign in with your Recruiter AI account.

It is a form for adding a person and their résumé to a role; it does not read the pages you visit
([more](../apps/extension/README.md)).

The local build only talks to `localhost:8000` and `localhost:3000`. **Settings → Integrations** also offers it as a
download; rebuild that file with `npm run package:web`.

## Tests

The backend suite **empties its database** after every test. Give it one of its own.

```bash
createdb -O recruiter_ai recruiter_ai_test
cd apps/api
export RECRUITER_AI_TEST_DATABASE_URL=postgresql+asyncpg://recruiter_ai@127.0.0.1:5432/recruiter_ai_test
APP_ENV=test DATABASE_URL=$RECRUITER_AI_TEST_DATABASE_URL .venv/bin/alembic upgrade head
.venv/bin/python -m pytest -q              # needs PostgreSQL and Redis running
```

```bash
cd apps/web && npm run typecheck && npm test && npm run build
cd apps/extension && npm run typecheck && npm test
```
