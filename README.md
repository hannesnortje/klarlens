# klarlens

**A privacy-first business-intelligence platform with selectable data sovereignty — first data source: email intelligence.**

Data lands in a schema-less **lake**, a two-stage pipeline refines the relevant parts into a query-ready **pool**, and a Lit 3 dashboard presents metrics, triage, and an LLM chat over the data. The first data source is **email**: it scans large mailboxes, evaluates each message with an LLM (online via Gemini, local via Ollama, or hybrid), and surfaces business-opportunity potential — with reversible **PII scrubbing** on any external path.

See [`klarlens-plan.md`](./klarlens-plan.md) for the full architecture and roadmap.

---

## Architecture at a glance

```
SOURCES → LAKE (raw, JSONB) → PIPELINE (Stage A embed/filter → Stage B LLM) → POOL (typed + pgvector) → METRICS/API → Dashboard
```

- **Backend** — FastAPI (pure JSON API: REST + WebSocket), Python. JWT auth, async SQLAlchemy, RQ background workers.
- **Frontend** — Lit 3 + Vite + TypeScript static SPA (web components, vanilla CSS, no UI framework).
- **Infra** — Postgres + pgvector (lake `raw` + pool `pool` schemas), Redis (task queue + WS pub/sub), MinIO (object storage), optional Ollama (local LLM).

---

## Prerequisites

- Docker + Docker Compose (the simplest path — runs the whole stack)
- For local (non-Docker) development: Python 3.11+ and Node 20+

---

## Quick start (Docker)

```bash
# 1. Configure environment
cp .env.example .env
#    Then edit .env and set, at minimum:
#      AES_ENCRYPTION_KEY  — python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
#      JWT_SECRET          — python -c "import secrets; print(secrets.token_urlsafe(48))"
#      ADMIN_PASSWORD      — your bootstrap admin password
#      GEMINI_API_KEY      — if using online LLM mode
#      GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET — if connecting Gmail via OAuth

# 2. Start the stack (dev mode: hot-reload + source bind-mounts via docker-compose.override.yml)
docker compose up -d --build

# 3. The backend auto-initializes the DB schema and seeds the admin user + default rubric on startup.
#    (For an explicit, migration-based init, see "Database migrations" below.)
```

Then open the dashboard and sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

### Service URLs / ports

| Service        | URL                                | Notes                                  |
|----------------|------------------------------------|----------------------------------------|
| Backend API    | http://localhost:9080              | OpenAPI docs at `/docs`, health `/health` |
| Frontend (dev) | http://localhost:6173              | `cd frontend && npm run dev`           |
| Postgres       | localhost:54320                    | user/db from `.env` (`postgres`/`klarlens`) |
| Redis          | localhost:63790                    | task queue + WS pub/sub                |
| MinIO          | localhost:9030 (API) / 9031 (console) | object storage                      |
| Ollama         | localhost:11434                    | local LLM (optional)                   |

> The frontend dev server proxies `/api` and `/ws` to `http://localhost:9080`.

---

## Local development (without Docker for the app)

Run infra in Docker, app processes on the host:

```bash
# Infra only
docker compose up -d db redis minio

# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m spacy download en_core_web_md && python -m spacy download de_core_news_md
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:54320/klarlens"
export REDIS_URL="redis://localhost:63790/0"
python -m lake.init_db          # create schema + seed admin/rubric
uvicorn main:app --reload --port 9080
# In another shell: the worker
python worker.py

# Frontend
cd frontend
npm install
npm run dev
```

---

## Authentication

JWT-based. The backend seeds a bootstrap admin (`ADMIN_EMAIL` / `ADMIN_PASSWORD`) on first init. The SPA shows a login screen, stores the token, and attaches it as a `Bearer` header to every API call and as a query param on WebSocket connections. All REST data routes and WS endpoints require a valid token; only `/`, `/health`, and the auth + Google-OAuth-redirect routes are public.

In **production** (`ENVIRONMENT=production`) the app refuses to start with an empty `JWT_SECRET`, `AES_ENCRYPTION_KEY`, or `ADMIN_PASSWORD`.

---

## Database migrations

Schema is managed with **Alembic** (async). For a clean/production deploy:

```bash
cd backend
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:54320/klarlens"
alembic upgrade head        # build/upgrade the schema
alembic revision --autogenerate -m "describe change"   # after editing models
```

`lake/init_db.py` is a dev convenience that also seeds the admin user + default rubric; it produces the same schema as the initial migration. Use `alembic upgrade head` as the source of truth for schema changes.

---

## Running tests

```bash
# Backend (needs Postgres + Redis running; uses a *_test database)
cd backend && source .venv/bin/activate
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:54320/klarlens"
export REDIS_URL="redis://localhost:63790/0"
pytest -q

# Frontend
cd frontend && npm test
```

---

## Dev vs production

- `docker-compose.yml` is the **production-safe base** (no `--reload`, immutable images, healthchecks).
- `docker-compose.override.yml` is auto-applied by `docker compose up` and adds dev hot-reload + source bind-mounts.
- Production-style run (ignores the override): `docker compose -f docker-compose.yml up -d --build`.

---

## Data sovereignty / LLM modes

Configure at runtime in the dashboard's **AI Settings** view (mode, cloud
provider, models, API keys — keys stored encrypted, changes hot-reload without
restarts). `.env` values act only as developer defaults underneath.

| Mode     | Provider   | Embeddings | Evaluation/Chat | Privacy posture                     |
|----------|------------|------------|-----------------|-------------------------------------|
| `online` | Gemini     | Gemini     | Gemini          | PII scrubbed before leaving the box |
| `online` | Claude     | Ollama     | Claude          | PII scrubbed; only Anthropic receives data (no embeddings API → local) |
| `hybrid` | Gemini/Claude | Ollama  | cloud vendor    | Local embeddings, cloud evaluation  |
| `local`  | —          | Ollama     | Ollama          | Nothing leaves the machine          |

Claude uses the official Anthropic SDK (default model `claude-haiku-4-5`);
production use requires Anthropic's commercial terms/DPA, same legal scaffolding
as for Google. The Anthropic key can only be set in the dashboard — there is
deliberately no environment fallback.

PII is pseudonymized via Microsoft Presidio (EN/DE) and re-hydrated locally; the token mapping and stored credentials are AES-encrypted at rest.

---

## Project structure

```
klarlens/
├── backend/                # FastAPI JSON API (REST + WebSocket)
│   ├── api/                # routers (emails, crm, rubrics, metrics, sources, jobs, auth), WS, schemas, auth
│   ├── sources/            # DataSource + email connectors (IMAP, Gmail API, Apple Mail)
│   ├── lake/               # SQLAlchemy models (raw + pool schemas), DB session, init_db
│   ├── pipeline/           # Stage A/B triage, retrieval, analytics (text-to-SQL)
│   ├── metrics/            # metrics/semantic layer
│   ├── providers/          # LLMProvider abstraction (Gemini / Ollama / hybrid)
│   ├── gateway/            # PII scrubbing (Presidio) + shared Fernet crypto
│   ├── jobs/               # RQ background tasks
│   ├── alembic/            # database migrations
│   ├── config.py           # centralized settings (pydantic-settings)
│   ├── main.py             # app entrypoint
│   └── worker.py           # RQ worker entrypoint
├── frontend/               # Lit 3 + Vite + TS SPA
│   └── src/
│       ├── components/     # web components (login, email-list/detail, crm, charts, data-chat, …)
│       ├── auth.ts         # JWT storage + fetch interceptor + WS authorization
│       └── index.css       # design tokens (CSS custom properties)
├── docker-compose.yml          # prod-safe base
├── docker-compose.override.yml # dev overrides (hot-reload, bind-mounts)
└── .env.example
```

> **Note on the `pool` layer:** the architecture talks about a lake/pool split, and the pool's
> typed/pgvector models live in `backend/lake/models.py` (alongside the raw-lake models), not in a
> separate `backend/pool/` package. The separation is logical (schemas `raw` vs `pool`), not a
> directory boundary.
