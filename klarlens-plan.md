# klarlens — Project Plan

**A privacy-first BI platform with selectable data sovereignty — first data source: email intelligence.**

klarlens is a business-intelligence platform. Data of any kind lands in a raw lake, a transformation layer refines the relevant parts into a query-ready pool, and a dashboard presents metrics, perspectives, and an LLM chat over the data. The **first data source** is email: it scans thousands of emails, evaluates them with an LLM (online via Gemini or Claude, local-only, or hybrid — the operator's choice), and surfaces business-opportunity potential. The platform is built so the immediate internal need (triage an 11,000+ email backlog) is delivered early and standalone, while the BI layering grows around it toward a sellable, DSGVO-compliant product.

---

## 0. Implementation Status (2026-06)

This document is the original design vision. It remains the guiding architecture; this section records where the built product has advanced past or deviated from the plan. Where they conflict, this section wins.

**Built and working:** Phases 1–3 in §13 (email triage, BI dashboard, chat-with-data incl. text-to-SQL analytics). Beyond the original plan: a second data source (**CRM Leads**) is live, proving the source-agnostic pool early; an **AI Settings** dashboard area configures the LLM mode/provider/model and API keys at **runtime** (DB-stored, encrypted, hot-reloaded) rather than by static config; the **Claude** provider is implemented alongside Gemini; an **Import History** backfill (batched, cancellable, deferred-AI) handles full mailboxes; the UI is responsive (mobile hamburger menu); and `./setup.sh` brings up the whole containerized stack in one command.

**Deviations from this document:**
- **MinIO removed.** The plan provisions MinIO for large-attachment object storage (§3.3, §3.4, §12, §14, Phase 1). Attachment-to-object-store was never implemented and MinIO has been removed as unused. If it's needed later it returns behind the `IngestionStore` interface (§3.2) — the design hook is intact.
- **PII NER models.** §8 specifies the spaCy `_lg` models; the deployed default is the `_md` models (configurable up to `_lg`), and entity coverage was widened beyond the original list (now also IBANs, street addresses/postcodes, and German VAT IDs).
- **LLM provider selection** is a runtime dashboard setting (AI Settings), not the "one-line config change" of §7. Claude uses local Ollama for embeddings (Anthropic has no embeddings API).

---

## 1. Goals & Scope

### What klarlens is

A **general BI platform, built from the ground up.** Email intelligence is the first data source and the first dashboard section — not the whole product. The lake → pool → metrics → dashboard layers are source-agnostic, so future sources (CRM, files, other mailboxes, APIs) plug in the same way.

### The two delivery goals

1. **Internal tool (now):** Triage the boss's 11,000+ unread emails and surface latent project opportunities while the company is between projects. This must not wait for the BI platform to be finished.
2. **Sellable product (later):** A privacy-first BI platform whose differentiator is **selectable data sovereignty** — online (Gemini, default), local-only (nothing leaves the machine), or hybrid, with PII scrubbing on any external path. Local-only is the strongest compliance pitch (à la silvernova) for the German/EU SME and legal market; online and hybrid serve customers who prioritise quality or cost. (The online provider is pluggable — Gemini is the default, but the abstraction is provider-agnostic.)

### Guiding principle — phased, no throwaway work

The email pipeline **ships first and standalone**. The lake/pool/dashboard layering wraps *around* it in later phases rather than blocking it. Every layer is built behind an interface so today's simple implementation (e.g. raw-in-Postgres) can graduate to a heavier one (object-store lake) without a rewrite. The near-term 11k-backlog goal is never buried under platform-building.

---

## 2. High-Level Architecture

A layered BI data flow, fully decoupled front-end/back-end. Email is the first source feeding the lake; the dashboard is the first consumer reading the pool.

```
 SOURCES          LAKE (raw)         TRANSFORM           POOL (curated)        SERVING
┌──────────┐    ┌─────────────┐    ┌─────────────┐     ┌──────────────┐     ┌──────────────┐
│ Email     │──► │ raw zone    │──► │ pipeline:   │ ──► │ pool zone    │ ──► │ Metrics layer│
│ (1st src) │    │ schema-less │    │ StageA filt │     │ structured + │     │      +       │
│ CRM/files │··► │ JSONB /     │    │ StageB LLM  │     │ pgvector     │     │ REST + WS API│
│ (future)  │    │ object store│    │ + scrubbing │     │ (SQL)        │     └──────┬───────┘
└──────────┘    └─────────────┘    └─────────────┘     └──────────────┘            │
                                                                                    ▼
                                                                        ┌──────────────────────┐
                                                                        │ Dashboard (Lit 3 SPA) │
                                                                        │  ▸ Email section:     │
                                                                        │    metrics + trends   │
                                                                        │    category/volume    │
                                                                        │    chat-with-inbox    │
                                                                        │  ▸ (future sections)  │
                                                                        └──────────────────────┘
```

**Decoupling:** the backend is a pure JSON API (REST + WebSocket); the Lit 3 dashboard is a separate static SPA and just one consumer — a CLI, mobile client, or another team's tool could be others. The API versions independently and stays stateless.

---

## 3. Storage — Lake & Pool

### 3.1 Two zones, one Postgres (for now)

Your model is correct: the **lake is schema-less (NoSQL-style)**, the **pool is structured (SQL)**. Postgres serves both, so it's one system to deploy, back up, and secure — which matters for the DSGVO/on-prem story and the Talos/Pulumi setup.

- **Lake — `raw` schema, JSONB.** Every email lands here untransformed: headers, parts, metadata, varying shapes. Append-only, immutable, the system of record. JSONB gives the schema-less landing zone without a separate NoSQL engine.
- **Pool — `pool` schema, relational + pgvector, partitioned by source.** The transformation layer writes typed, scored, categorized, embedded results here. **The pool is not one undifferentiated blob — it is organized by source.** Email data lives in its own source-scoped partition (`pool.email.*`); future sources get their own (`pool.crm.*`, etc.). Email data is email data: email metrics, analytics, and chat operate strictly over email records and never bleed into other sources' data. This is what the metrics layer and dashboard query.
- **Lineage:** each pool row references its source raw row by ID — a trivial join inside one database (a distributed join if the zones were separate systems).

> **Scoping rule (important):** the lake is *shared* (all sources land in one raw zone); the pool is *partitioned by source*. Every dashboard section is bound to one source partition, and its metrics + chat operate only within that scope. A future cross-source "chat over the whole pool" would be its own separate section with its own cross-source retrieval — supported by the architecture but **explicitly not built now**.

### 3.2 The `IngestionStore` interface (graduation path)

Raw landing sits behind an `IngestionStore` interface so "raw → Postgres JSONB" can later become "raw → MinIO/object store" or "raw → MongoDB" **without touching the pipeline**. Same abstraction pattern as connectors and LLM providers.

**When to physically split the lake (not yet):** very high volume; raw-ingestion vs. analytical-query loads contending for resources; or genuinely unstructured blobs. At that point graduate to object-store + Parquet, or a document store, behind the same interface.

### 3.3 Large binaries → object storage (deferred — see §0)

> **Superseded:** attachment-to-object-store was never implemented and MinIO has been removed. Email body + metadata live in Postgres today; large attachments are not split out yet. When that need arrives, the split returns behind the `IngestionStore` interface (§3.2).

Original intent: don't stuff multi-MB attachments into JSONB. Store email body + metadata in Postgres; put large attachments in object storage with a reference — a small split that pre-shapes the eventual object-store lake.

### 3.4 What's stored

Raw emails (lake); cleaned text, metadata, embeddings, Stage B extraction results, rubrics, metric definitions, and dashboard config (pool); large binaries (object store).

---

## 4. Data Sources & Ingestion

### 4.1 Source-agnostic model

Email is one `DataSource`; the lake doesn't care what lands. A `DataSource` declares how it fetches and how its raw records map into the lake. Future sources implement the same contract.

### 4.2 Email connectors

All email sources normalize to one internal format right after ingestion; the pipeline never knows where an email came from.

`EmailConnector` interface: `fetch_since(date)` (incremental), `fetch_batch(offset, limit)` (paginated backlog), `get_message(id)`.

Build order:
1. **IMAP connector** — covers Gmail (app password) *and* Apple Mail (an IMAP/Exchange client whose mailbox usually lives on a reachable server). One connector, two sources.
2. **Gmail API connector** — more robust for large mailboxes (pagination, labels, no IMAP throttling).
3. **Apple Mail `.emlx`** — direct parse from `~/Library/Mail/V10/`, only if server IMAP isn't available.

### 4.3 Normalized schema

Every connector outputs a `CleanEmail` — parsed, signatures/quoted replies/disclaimers stripped, metadata extracted. The raw original still lands in the lake; `CleanEmail` is the cleaned projection the pipeline consumes.

---

## 5. Transformation — the Relevance Pipeline

Reads from the lake, writes structured results to the pool. The "relevance out of the lake into the pool" step.

### 5.1 Two-stage evaluation

Don't run the LLM on everything.

**Stage A — cheap filter (knocks out 60–80%):**
- Embed every email with a **multilingual** model (`bge-m3` / `e5-multilingual`) — essential for the German + English mix.
- Cluster and dedupe threads.
- Rule-based pre-filters drop newsletters, `no-reply`, automated mail, calendar invites.

**Stage B — LLM evaluation (survivors only):**
- Per email → structured JSON: `category`, `sender_intent`, `is_business_opportunity`, `urgency`, `summary`, `suggested_action`, `confidence`.
- Batched; the 11k backlog is a batch/overnight job, not real-time.
- Goes through the **`LLMProvider` abstraction** (§7) and the **PII-scrubbing gateway** (§8) before any external call.

> Stage B drives the provider's **HTTP API** (Gemini `generateContent`), not a CLI. Coding assistants like Claude Code / Antigravity are used to *build* klarlens, never to run inference inside it.

### 5.2 Scoring

Relevance = **project-opportunity score**, scored against the **active rubric** (§6), not generic importance. Typical signals: RFQs, partnership inquiries, lead intros, unanswered client questions, expiring deadlines — but the rubric is user-defined.

---

## 6. Configurable Rubric (multi-tenant core)

The rubric — categories + the definition of a "project opportunity" — is **data the user owns and edits in the dashboard**, not code.

- CRUD via REST (`/api/v1/rubrics`), edited in a `<rubric-editor>` component.
- Structured object: named categories, per-category criteria, and the opportunity definition Stage B scores against.
- Stage B loads the **active** rubric at evaluation time and injects it into the prompt. Change rubric → re-run → different results, no redeploy.
- **Why it matters:** makes the product multi-tenant — each customer defines what "opportunity" means for their business — and unblocks the build now, since no domain knowledge is needed up front.

---

## 7. LLM Provider Abstraction

Stage B (and chat) never talk to a vendor directly — they call an `LLMProvider` interface (`evaluate()`, `chat()`), provider selected by config. A thin adapter normalizes each provider (Gemini, Claude, local Ollama/vLLM) to one internal request shape, so switching is a one-line config change and providers can be benchmarked on the same data.

**Three first-class, operator-selected modes** — equal options, none the "real" target:

| # | Mode | Provider | Trade-off |
|---|------|----------|-----------|
| 1 | **Online only** | **Gemini API** — build-phase default (Claude/others pluggable) | Strong quality, low setup; content leaves the machine (mitigated by the PII gateway) |
| 2 | **Local only** | Open-weights (Qwen 2.5 / Llama 3.3) via Ollama/vLLM | Full sovereignty, nothing leaves; needs GPU, quality varies |
| 3 | **Hybrid** | Route by sensitivity — cloud (Gemini) for low-risk, local for personal data | Cloud quality + on-prem privacy; most tuning |

Mode is a deployment setting; the same pipeline runs all three. Build phase uses **mode 1**.

---

## 8. PII-Scrubbing Gateway (anonymization)

A first-class component between the pipeline and any **external** provider — the local-gateway idea made concrete.

- **You can't be anonymous to the provider** — any cloud API call needs a key tied to billing. There is no anonymous Gemini/Claude/OpenAI access.
- **Reversible Anonymization:** A local pass pseudonymizes/tokenizes names, addresses, emails, phone numbers using Microsoft Presidio and caches/stores this mapping in an encrypted local database table `pii_mappings`. Scrubbed text goes out (e.g. `[PERSON_1] asked [COMPANY_2] about a project`).
- **Response Re-hydration:** Once the cloud LLM returns a structured response using anonymized placeholders (e.g., `suggested_action`: `Reply to [PERSON_1]`), the response is mapped back (re-hydrated) locally before being written to the SQL pool.
- **Language Models:** Uses spaCy pipelines for German and English to ensure robust cross-lingual Named Entity Recognition (NER). The deployed default is the medium models (`de_core_news_md` / `en_core_web_md`), configurable up to `_lg` for maximum recall. Coverage includes persons, emails, phone numbers, IBANs, street addresses/postcodes, and German VAT IDs.

| Mode | Provider sees | DSGVO posture |
|------|---------------|----------------|
| Online, plain | Full content | Weakest — needs a data-processing agreement |
| Online, scrubbed | De-identified text only (Re-hydrated locally) | Strong — PII never leaves |
| Hybrid | Only non-sensitive mail | Strong, with cloud performance where safe |
| Local | Nothing outside the machine | Strongest — full sovereignty |

> **Compliance caveat:** the boss's 11k emails contain clients' personal data. Plain cloud send may already be a DSGVO concern. The gateway is used **from the start**, including the backlog run — it's needed for the product regardless, so it's not throwaway work.

---

## 9. Serving Layer — Metrics & API

### 9.1 Metrics / semantic layer

The pool exposes **defined metrics and dimensions** the dashboard reads, so widgets aren't hardcoded SQL. Metrics are defined **per source partition** — the email section's metrics query `pool.email.*` only: opportunity count/score over time, category distribution, volume by sender/period, unreviewed backlog. A future section over another source defines its own metrics against its own partition — this is what makes the dashboard *general BI* rather than an email-only view.

### 9.2 API surface — two transports

**REST** — the bulk (request/response): list/query emails, get detail, mark reviewed, fetch metrics, manage rubrics & dashboard config.
- JSON, versioned `/api/v1/`. CORS locked to the frontend origin in prod.
- **Auth** — token-based (`Bearer`), stateless, multi-client ready.
- **OpenAPI** → `openapi-typescript` → typed TS interfaces for Lit. Compile-time contract safety. (REST only.)

**WebSocket** — first-class transport for live push and stream communication:

| Endpoint | Purpose |
|----------|---------|
| `/ws/jobs/{job_id}` | Backlog-run / ingestion progress + streamed results |
| `/ws/inbox` | New-mail / sync-status push |
| `/ws/chat` | Streamed chat-with-data answers (token-by-token) |

- **WebSocket Implementation:** FastAPI WebSocket handlers track active connections using a connection manager. Auth handshakes are performed on connection initiation using queries/tokens.
- **Frontend Reconnection:** Lit components implement automatic exponential backoff reconnection logic on connection drop.
- **Background Tasks:** Supported by a persistent queue (Redis + RQ/Celery) so large ingestion jobs run out-of-band and broadcast status updates over WebSockets.
- **Multi-instance scaling:** WS fan-out behind a load balancer uses Redis pub/sub (already required for the task queue).

---

## 10. Vector Store & Chat-with-Data (RAG)

- **Vector store is foundational** — Stage A embeddings power dedupe/clustering, semantic search, and "more like this." Lives in pgvector; no separate vector DB (Pinecone/Weaviate/Qdrant) needed at this scale.
- **RAG is *not* used for triage** — each email is judged on its own content against the rubric; retrieving neighbours adds cost/noise without improving the per-email judgment.
- **Chat-with-data is a dashboard feature, scoped to its section** — the "perspective + chat" in the email section. The **email-section chat retrieves and answers over email records only** (`pool.email.*`); retrieval is filtered to the email partition so it cannot bleed into or hallucinate from other sources' data. Cross-record Q&A within email ("what projects has client X discussed with us?") reuses Stage A embeddings.
- **A whole-pool / cross-source chat is a *different section* — not built now.** The architecture supports it (it would do cross-source retrieval over multiple pool partitions), but it is explicitly out of scope for the current build.

### Chat — what it takes

Foundation already present (embeddings, pgvector, `LLMProvider`, PII gateway). Added:

| Part | Size | Notes |
|------|------|-------|
| Chunking | small | Split long threads into passages at embed time. |
| Retrieval fn | small | Embed question → pgvector top-k. ~30 lines. |
| Hybrid retrieval | medium | Vector + Postgres full-text (BM25) + metadata filters, **scoped to `pool.email.*`**. Near-mandatory: proper nouns (client names, project codes) are what users search by and what embeddings handle worst. |
| Chat endpoint | medium | `POST /api/v1/chat` (email-scoped) → retrieve → grounded prompt → provider → answer + sources. Stream over `/ws/chat`. |
| Conversation state | small | Multi-turn history passed back each call; threads in Postgres. |
| `<data-chat>` UI | medium | Lives in the email section; chats over email records only. Messages + input + **clickable source citations** that jump to the source email. Citations make it trustworthy vs. a hallucination box. |

**Real work:** retrieval quality (hybrid for proper nouns), grounding/citations, scope filters. Plumbing is quick; quality is the time sink. **Estimate on top of triage:** prototype in days; solid version ~1–2 weeks.

---

## 11. Frontend — Lit 3 Dashboard

Native web components, no framework runtime (fits Web4x/ONCE). Static assets; talks REST (`fetch`) + WebSocket. The dashboard is a **generic shell hosting sections/widgets**; the email section is the first to live in it.

### Component tree

- `<klarlens-app>` — root; routing + global state (`@lit/context`, no Redux).
- `<dashboard-shell>` — generic BI frame; lays out sections/widgets, hosts future sources.
- **Email section:**
  - `<opportunity-metrics>` — opportunity count/score trends over time.
  - `<category-analytics>` — category distribution + volume analytics.
  - `<email-list>` / `<email-card>` / `<email-detail>` — triage inbox + model reasoning + suggested action.
  - `<data-chat>` — chat-with-inbox, **email records only**; opens `/ws/chat`, shows source citations. (A whole-pool chat is a separate future section, not built now.)
- `<rubric-editor>` — user-owned categories + opportunity definition (§6).
- `<run-dashboard>` — live ingestion/backlog progress; opens `/ws/jobs/{id}`.
- Primitives: `<chart-*>`, `<filter-bar>`, `<category-chip>`, `<score-indicator>`.

### Styling & Components

- **Vanilla CSS:** Built purely with Vanilla CSS and Lit 3 styles (i.e. inside component `static styles`). No third-party UI framework (like Shoelace) or tailwind utility classes.
- **Custom Design Tokens:** Shared design tokens (colors, padding, fonts) are defined as CSS variables at the root level (`:host` / `:root`) for visual cohesion.

### Tooling

- **Vite** dev/bundler (first-class Lit). **TypeScript** throughout, types generated from OpenAPI. Charts via a lightweight lib (e.g. uPlot/Chart.js) wrapped in Lit components. Ships as static files — identical on Kubuntu (dev) and the Mac Studio (deploy).

---

## 12. Repository Layout

Monorepo so OpenAPI → TS generation stays in sync. Splittable later.

```
klarlens/                   # github.com/klarlens
├── backend/                # FastAPI, Python — pure JSON API — PyPI: klarlens
│   ├── sources/            # DataSource contract; email connectors (imap, gmail, applemail)
│   ├── lake/               # IngestionStore interface; postgres-jsonb impl (+ object store for blobs)
│   ├── pipeline/           # stage_a (embeddings), stage_b (LLM) — lake -> pool
│   ├── pool/               # (implemented inside lake/models.py — see note below) structured + pgvector models (sqlalchemy), partitioned by source (pool.email.*)
│   ├── metrics/            # metrics/semantic layer, defined per source partition
│   ├── providers/          # LLMProvider: gemini (online default), claude, local (config-selected)
│   ├── gateway/            # PII scrubbing (Presidio) & encrypted token mapping (pii_mappings)
│   ├── api/                # REST routers, WS endpoints, Pydantic schemas + event models
│   ├── jobs/               # Background task queue workers (Redis + RQ / Celery)
│   └── main.py
├── frontend/               # Lit 3 + Vite + TS — static SPA — npm: @klarlens/frontend
│   ├── src/dashboard/      # shell + sections
│   ├── src/components/
│   ├── src/api/            # generated REST types + fetch client + WS client
│   └── src/store/
└── docker-compose.yml      # postgres+pgvector, redis, ollama, backend, worker, frontend (nginx)
                            # + setup.sh one-command installer; see §0 (MinIO removed)
```

> **Implementation note:** the pool's typed/pgvector models are defined in `backend/lake/models.py`
> alongside the raw-lake models rather than in a separate `backend/pool/` package. The lake↔pool
> separation is enforced at the database-schema level (`raw.*` vs `pool.*`), not by directory. The
> backend also adds `config.py` (centralized settings) and `alembic/` (migrations), which post-date
> this diagram.

---

## 13. Phased Build Order

Triage ships first; BI layering grows around it. Each phase is usable on its own.

### Phase 1 — Email triage (delivers the 11k-backlog goal)
| # | Step | Output |
|---|------|--------|
| 1 | **Contract** | Pydantic schemas: `CleanEmail`, `Rubric`, Stage B result, REST + WS event models. |
| 2 | **Lake + pool storage** | Postgres: `raw` JSONB zone behind `IngestionStore`, `pool` schema + pgvector; MinIO for blobs. |
| 3 | **Email source** | `DataSource` + `EmailConnector`; IMAP first (Gmail + Apple Mail), Gmail API second. |
| 4 | **Stage A** | Multilingual embeddings → dedupe/cluster, pre-rank; rule filters. |
| 5 | **Provider + gateway** | `LLMProvider` (Gemini first; Claude/local pluggable) + PII-scrubbing gateway. |
| 6 | **Rubric + Stage B** | Rubric CRUD; Stage B loads active rubric → structured extraction to pool. |
| 7 | **API + auth** | REST routers, WS (jobs/inbox), token auth, CORS, OpenAPI export. |
| 8 | **Triage UI** | `<email-list/card/detail>`, `<rubric-editor>`, `<run-dashboard>`. |
| 9 | **Backlog run** | Process the 11k (scrubbed → Gemini), tune thresholds. **← internal goal met** |

### Phase 2 — BI dashboard
| # | Step | Output |
|---|------|--------|
| 10 | **Metrics layer** | Defined metrics/dimensions over the pool. |
| 11 | **Dashboard shell** | `<dashboard-shell>` generic frame + section hosting. |
| 12 | **Email section** | `<opportunity-metrics>`, `<category-analytics>` + charts. |

### Phase 3 — Chat-with-data
| # | Step | Output |
|---|------|--------|
| 13 | **Chunking + hybrid retrieval** | Passage chunks; vector + BM25 + metadata filters. |
| 14 | **Chat endpoint + UI** | `/api/v1/chat`, `/ws/chat`, `<data-chat>` with citations. |

### Phase 4 — Platform generalization (sellable)
| # | Step | Output |
|---|------|--------|
| 15 | **2nd data source** | Prove the source-agnostic lake with a non-email source. |
| 16 | **Multi-tenant + deploy modes** | Per-customer rubrics/config; local-only & hybrid LLM modes; Talos/Pulumi deploy. |

---

## 14. Decisions

- **Product shape → general BI platform from the ground up.** Email is the first data source + first dashboard section; lake/pool/metrics/dashboard are source-agnostic.
- **Storage → lake (`raw` JSONB) + pool (`pool` relational + pgvector) in one Postgres**, behind an `IngestionStore` interface. (Originally also MinIO for large binaries; removed — see §0.) Physically separate lake only later, no rewrite.
- **Pool is partitioned by source; lake is shared.** Email data is email data (`pool.email.*`). Each dashboard section is bound to one source partition; its metrics and chat operate only within that scope.
- **Email-section chat → email records only.** A whole-pool / cross-source chat is a separate future section, explicitly not built now.
- **Email section shows → opportunity metrics & trends + category/volume analytics + chat.** (All three selected.)
- **Rubric → user-configurable in the dashboard** (multi-tenant core).
- **Scrubbing → Reversible PII gateway from the start**, including the backlog run. Uses Microsoft Presidio for anonymization and stores mapping in a local encrypted database to re-hydrate response content.
- **API Transport → REST (FastAPI) + WebSockets** (reconnection handles in frontend, session tracker in backend).
- **Background Tasks → Redis + RQ (or Celery)** backend worker queue to handle large ingestion batch jobs out-of-band.
- **Frontend Design → Vanilla CSS Lit 3 components** utilizing component-level CSS custom properties, avoiding third-party component libraries or utilities (e.g., Shoelace, Tailwind).
- **LLM → three first-class modes** (online, local-only, hybrid); build phase default is **Gemini** (online) via `generateContent` behind `LLMProvider`. The online provider is pluggable — Claude and others swap in by config.
- **Vector store** foundational (pgvector); **RAG = chat-with-data dashboard feature**, not triage.
- **Phasing →** triage ships first and standalone (Phase 1); BI/chat/generalization follow without blocking it.
- **Dev tooling →** Claude Code / Antigravity to build (not runtime inference).
- **Project name → `klarlens`.** Web search shows no collision. **Confirm before public commit:** GitHub org `github.com/klarlens`, npm `@klarlens/*`, PyPI `klarlens`, domain `klarlens.com`/`.de`, and a quick EUIPO/DPMA trademark check.
