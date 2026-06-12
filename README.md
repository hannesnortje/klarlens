# klarlens

**A privacy-first business-intelligence platform with selectable data sovereignty — first data source: email intelligence.**

Data lands in a schema-less **lake**, a two-stage pipeline refines the relevant parts into a query-ready **pool**, and a Lit 3 dashboard presents metrics, triage, and an LLM chat over the data. The first data source is **email**: it scans large mailboxes, evaluates each message with an LLM (online via Gemini or Anthropic Claude, local via Ollama, or hybrid), and surfaces business-opportunity potential — with reversible **PII scrubbing** on every external path (classification, embeddings, chat, and analytics).

See [`klarlens-plan.md`](./klarlens-plan.md) for the full architecture and roadmap.

---

## What the dashboard does today

- **Triage Inbox** — KPI strip (active opportunities, urgency, classified volume), ingestion-trend and category charts, filterable email list (opportunities / all / unreviewed / archive), detail view with re-hydrated PII, mark-as-reviewed workflow.
- **AI Opportunity Chat** — ask questions in natural language; retrieval-augmented answers with source citations, plus a text-to-SQL analytics branch that renders live charts/tables from your data.
- **CRM Leads** — ingest deals, AI opportunity evaluation, review workflow.
- **Rubrics Config** — edit the classification rubric (categories + opportunity definition) the LLM judges against; activate per schema.
- **Data Sources** — connect Gmail (OAuth/PKCE), any IMAP server, or local Apple Mail; **Sync Now** (incremental), **Import History** (full-mailbox backfill: batched, deduplicated, cancellable, with optional deferred AI analysis and a later "Process now"), live job tracker with cancel.
- **AI Settings** — pick the processing mode (online / hybrid / local) and cloud provider (Gemini or Claude), enter API keys (stored encrypted, never displayed again), configure Ollama and test connections — all hot-reloaded, no restarts.
- **Responsive UI** — works on desktop and phones (mobile hamburger menu); tooltips on every action button.

---

## Architecture at a glance

```
SOURCES → LAKE (raw, JSONB) → PIPELINE (Stage A embed/filter → Stage B LLM) → POOL (typed + pgvector) → METRICS/API → Dashboard
```

- **Backend** — FastAPI (pure JSON API: REST + WebSocket), Python. JWT auth, async SQLAlchemy, RQ background workers, runtime (DB-stored) LLM settings.
- **Frontend** — Lit 3 + Vite + TypeScript static SPA (web components, vanilla CSS, no UI framework).
- **Infra** — Postgres + pgvector (lake `raw` + pool `pool` schemas), Redis (task queue + WS pub/sub), optional Ollama (local LLM/embeddings).
- **LLM providers** — Gemini and Anthropic Claude (cloud, behind the PII gateway) and Ollama (local), selectable at runtime in AI Settings.

---

## Prerequisites

- Docker + Docker Compose (the simplest path — runs the whole stack)
- For local (non-Docker) development: Python 3.11+ and Node 20+

---

## Quick start (one command)

```bash
git clone <repo-url> klarlens && cd klarlens
./setup.sh
```

`setup.sh` generates the three bootstrap secrets into a fresh `.env` (first run
only — an existing `.env` is never touched), builds and starts the entire stack
(database, Redis, Ollama, backend API, worker, and the nginx-served frontend),
waits for the backend to become healthy, and prints the dashboard URL plus the
generated admin password. Re-running it just restarts the stack.

Then open **http://localhost:6173** and sign in with the printed credentials.

> **LLM provider and API keys are NOT configured in `.env`** — after logging in,
> open the dashboard's **AI Settings** view to pick the mode (online/hybrid/local),
> the cloud provider (Gemini or Claude), and enter API keys (stored encrypted,
> hot-reloaded without restarts).

### macOS (Mac Studio / Apple Silicon)

```bash
# One-time prerequisites
brew install git
brew install orbstack            # or Docker Desktop — either provides `docker compose`

git clone <repo-url> klarlens && cd klarlens
./setup.sh                       # same one command — everything runs in containers

# Optional — fast local AI: run Ollama natively (Metal GPU; the container is CPU-only on macOS)
brew install --cask ollama
ollama pull gemma2 && ollama pull nomic-embed-text
#   → in AI Settings, set the Ollama URL to http://host.docker.internal:11434
```

### Manual start (instead of `setup.sh`)

```bash
cp .env.example .env
#  Set the three bootstrap secrets (generators are in the file):
#    AES_ENCRYPTION_KEY, JWT_SECRET, ADMIN_PASSWORD
#  Optional: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET — only if connecting Gmail via OAuth
docker compose -f docker-compose.yml up -d --build   # full stack incl. frontend
```

The backend auto-initializes the DB schema and seeds the admin user + default
rubric on startup. (For explicit migration-based init, see "Database migrations".)

### Service URLs / ports

| Service     | URL                       | Notes                                       |
|-------------|---------------------------|---------------------------------------------|
| Frontend    | http://localhost:6173     | nginx container (prod-style); Vite dev server in dev mode |
| Backend API | http://localhost:9080     | OpenAPI docs at `/docs`, health `/health`   |
| Postgres    | localhost:54320           | user/db from `.env` (`postgres`/`klarlens`) |
| Redis       | localhost:63790           | task queue + WS pub/sub                     |
| Ollama      | localhost:11434           | local LLM/embeddings (optional)             |

> The frontend (nginx in prod, Vite in dev) proxies `/api` and `/ws` to the backend.

---

## Local development (without Docker for the app)

Run infra in Docker, app processes on the host:

```bash
# Infra only
docker compose up -d db redis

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

- `docker-compose.yml` is the **production-safe base** (no `--reload`, immutable images, healthchecks) and includes the nginx-served **frontend** container.
- `docker-compose.override.yml` is auto-applied by `docker compose up` and adds dev hot-reload + source bind-mounts. It also assigns the `frontend` container a `prod-only` profile, so plain `docker compose up` does **not** start it — in dev you run the Vite dev server (`cd frontend && npm run dev`) on the same port 6173.
- Production-style run (ignores the override, starts the frontend container): `docker compose -f docker-compose.yml up -d --build` — this is what `setup.sh` runs.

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

### PII anonymisation

Every cloud-bound path is pseudonymised before leaving the machine — Stage B
classification, the embedding calls, the chat question and RAG context, and the
analytics (text-to-SQL) branch — and re-hydrated locally, so the dashboard
always shows real names. Detection (Microsoft Presidio, EN/DE, medium spaCy
models — configurable up to `_lg`) covers persons, email addresses, phone
numbers, **IBANs, street addresses & postcodes, German VAT IDs**, and
locations/organisations, with German salutation/pronoun false-positive guards.
The token↔value mapping and all stored credentials are AES-256-encrypted at
rest. Note: pseudonymisation is reversible by design and remains personal data
under GDPR — cloud modes still need the usual DPA/legal scaffolding.

### macOS / Apple Silicon note

The whole stack runs natively on arm64 (Mac Studio etc.). For **local mode**,
prefer the native [Ollama macOS app](https://ollama.com) over the Ollama
container — Docker on macOS gets no GPU, while native Ollama uses Metal. Point
AI Settings at `http://host.docker.internal:11434` (containerized backend) or
`http://localhost:11434` (host-run backend).

---

## Project structure

```
klarlens/
├── backend/                # FastAPI JSON API (REST + WebSocket)
│   ├── api/                # routers (emails, crm, rubrics, metrics, sources, jobs, settings, auth), WS, schemas
│   ├── sources/            # DataSource + email connectors (IMAP, Gmail API, Apple Mail) incl. batched history fetch
│   ├── lake/               # SQLAlchemy models (raw + pool schemas + app settings), DB session, init_db
│   ├── pipeline/           # Stage A/B triage, retrieval, analytics (text-to-SQL)
│   ├── metrics/            # metrics/semantic layer
│   ├── providers/          # LLMProvider abstraction (Gemini / Claude / Ollama / hybrid) + runtime settings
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
