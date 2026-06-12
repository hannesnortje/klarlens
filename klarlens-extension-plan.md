# klarlens — Extension Plan: Real Data, Conversational BI, and Production Deployment

This extension plan structures the next phase of development for **klarlens**, taking it from a local docker-compose environment into a fully operational, testable, and deployable product. 

---

## Status (2026-06)

- **Milestone 1 — Real Mailbox Ingestion: ✅ Delivered.** Gmail API (OAuth2/PKCE) and Apple Mail connectors, IMAP, and the Data Sources dashboard are built, plus an **Import History** full-mailbox backfill (batched, deduplicated, cancellable, with optional deferred AI processing) that went beyond the original scope.
- **Milestone 2 — Conversational BI (Text-to-SQL): ✅ Delivered.** The chat has both a RAG retrieval branch and a sandboxed read-only text-to-SQL analytics branch that renders live charts/tables; PII is pseudonymised on every cloud path.
- **Milestone 3 — Production Deployment: ◻ Pending.** Not started. A single-machine path now exists (`./setup.sh` brings up the full containerized stack — see README), which covers the Mac Studio target; the Pulumi/Talos Kubernetes work below remains future.

Beyond these milestones, the product also gained an **AI Settings** dashboard area (runtime, DB-stored LLM provider/model/API-key configuration with a Claude provider added alongside Gemini) and a responsive/mobile UI. **MinIO was removed** (it was unused); the deployment notes below that reference it are superseded.

---

## Roadmap Overview

```
 MILESTONE 1  ✅                  MILESTONE 2  ✅                MILESTONE 3  ◻
┌─────────────────────────┐      ┌────────────────────────┐     ┌────────────────────────┐
│ Real Mailbox Ingestion  │ ───► │   Conversational BI    │───► │  Production Deploy     │
│  ▸ Gmail API (OAuth2)   │      │   ▸ Text-to-SQL Agent  │     │  ▸ Pulumi IaC          │
│  ▸ Apple Mail (.emlx)   │      │   ▸ Safe Sandbox SQL   │     │  ▸ Talos Linux K8s     │
│  ▸ Ingestion dashboard  │      │   ▸ Dynamic SVG Charts │     │  ▸ Secrets/Monitoring  │
└─────────────────────────┘      └────────────────────────┘     └────────────────────────┘
```

---

## Milestone 1: Real Mailbox Ingestion (Testing with Your Mailbox) — ✅ Delivered

Currently, we have a prototype IMAP connector. To test with large, real-world personal mailboxes without throttling or MFA lockout, we will build native Gmail API and local directory connectors.

### 1.1 Gmail API Ingestion Connector
* **OAuth2 Authentication Flow:**
  * Implement an OAuth2 flow in the backend using `google-auth-oauthlib`.
  * Store credentials (access tokens + refresh tokens) securely in the PostgreSQL `pool` schema, associated with the source configuration.
  * API Endpoint: `/api/v1/sources/google/authorize` and `/api/v1/sources/google/callback` to handle redirects.
* **Connector Implementation:**
  * Build `GmailAPIConnector(EmailConnector)` in `backend/sources/connector.py`.
  * Use Gmail's history API or incremental timestamp queries (`q=after:YYYY/MM/DD`) to fetch new emails efficiently.
  * Support paging to handle thousands of historical messages in background worker chunks.

### 1.2 Local Apple Mail (`.emlx`) Parser
* **Local File Connector:**
  * Build `AppleMailConnector(EmailConnector)` to scan local Apple Mail directory folders (e.g., `~/Library/Mail/V10/`).
  * Parse raw `.emlx` files containing email metadata, raw headers, and MIME body.
  * Useful for developers wanting to test offline by pointing the connector directly to a directory path.

### 1.3 Ingestion Dashboard UI
* Add a "Data Sources" section in the UI to configure and manage active connectors.
* Buttons to "Connect Gmail" (launches OAuth pop-up) or "Configure Local Directory".
* Detailed progress indicators showing active sync status, total emails scanned, and opportunity detection counts.

---

## Milestone 2: Conversational BI via Text-to-SQL — ✅ Delivered

Currently, our chat interface operates as a RAG (Retrieval-Augmented Generation) document search. We will add a **Text-to-SQL** engine so users can ask statistical and trend-based questions over their curated data pool.

### 2.1 Text-to-SQL Translation Layer
* Create an LLM service in the backend that takes a natural language query (e.g., *"How many high-value leads did we get each week in May?"*) along with the PostgreSQL pool schema definition.
* The LLM generates a read-only PostgreSQL query targeting the `pool` schema tables.

### 2.2 Security & Query Sandboxing (Critical)
* Strict isolation to prevent SQL injections or unauthorized data reads:
  * Restrict execution using a read-only database connection user.
  * Parse the generated SQL AST (Abstract Syntax Tree) using `sqlparse` before execution to verify it contains *only* `SELECT` statements and only references the user's allowed table partitions (e.g. `pool.emails`, `pool.crm_deals`).
  * Prevent access to core tables (`raw.*`, `user.*`, `pii_mappings`).

### 2.3 Result Visualization Engine
* The LLM classifies the query result type:
  * `chart_line`: For time-series queries.
  * `chart_bar`: For categorical/volume groupings.
  * `table`: For lists of items.
  * `metric_value`: For single numbers (e.g., total sum).
* The API returns the raw database rows along with the suggested visualization config.
* The frontend `<data-chat>` renders the output dynamically as a responsive SVG chart, a clean table, or a KPI metric box instead of plain text.

---

## Milestone 3: Production Deployment (Talos Linux & Pulumi) — ◻ Pending

Once the system works perfectly on real datasets and possesses advanced conversational features, we will package the entire stack for reliable, sovereign production hosting.

> **Single-machine path already exists:** `./setup.sh` builds and starts the full containerized stack (database, Redis, Ollama, backend, worker, nginx frontend) and generates secrets — enough for the Mac Studio target. The Kubernetes/IaC work below is for multi-node, managed hosting.

### 3.1 Pulumi Infrastructure-as-Code (IaC)
* Define the infrastructure components in Python or TypeScript using Pulumi.
* Supported providers: Local virtual machines (Proxmox/Hetzner) or Cloud VMs.
* Provisioning of:
  * Virtual networks and security group rules.
  * PostgreSQL databases with pgvector extension enabled.
  * Persistent storage volumes for Postgres data and Redis queues. (MinIO was removed; if large-attachment object storage is reintroduced later it returns behind the `IngestionStore` interface.)

### 3.2 Talos Linux Configurations
* Talos Linux is a modern, API-managed, security-focused Linux distribution built specifically to run Kubernetes with zero SSH access.
* Define `controlplane.yaml` and `worker.yaml` files.
* Deploy a lightweight Kubernetes cluster (K3s/Talos) to orchestrate:
  * Deployment configurations for `klarlens-backend` and `klarlens-frontend`.
  * Daemon sets for the RQ background workers.
  * Secrets management (SSL certificates via Let's Encrypt, encryption keys).
  * Safe networking rules ensuring the Ollama container only speaks with the local network (absolute sovereignty).
