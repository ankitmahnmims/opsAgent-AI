# OpsPilot AI

An AI-powered Platform Operations Assistant that automates DevOps workflows, manages access requests, and assists Platform Engineers — built on FastAPI, Agno, and Gemini.

---

## What It Does

OpsPilot AI acts as an intelligent internal platform engineer. It reads requests from multiple sources (email, API, Google Chat), understands user intent using Gemini, and orchestrates the right workflow — access provisioning, incident triage, Kubernetes diagnostics, and more.

**Key principle:** The LLM never directly executes privileged actions. It only parses intent and extracts structured data. All privileged operations are performed by deterministic backend services after policy validation and approvals.

---

## Architecture

```
Inbound Sources          Core                        Outbound
─────────────────        ──────────────────────      ─────────────
Gmail            ──▶     Coordinator Agent           GitHub API
Google Chat      ──▶     (Agno + Gemini)             Gmail API
REST API         ──▶          │                      Google Chat
                         Specialized Agents          Kubernetes
                              │                      Prometheus
                         Workflows
                              │
                         PostgreSQL (state + audit)
                         Redis (cache)
```

### Layer Separation

| Layer | Responsibility |
|---|---|
| `api/` | HTTP endpoints only — no business logic |
| `agents/` | Agno agents — LLM intent parsing only |
| `prompts/` | All LLM prompt templates |
| `workflows/` | Business logic — validate, approve, execute, audit |
| `tools/` | Async wrappers around integrations |
| `integrations/` | Raw API clients (Gmail, GitHub, K8s, etc.) |
| `services/` | Domain services (requests, audit logs) |
| `models/` | SQLAlchemy ORM models |
| `schemas/` | Pydantic request/response shapes |

---

## Tech Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| API Framework | FastAPI |
| AI Framework | Agno |
| LLM | Gemini 2.5 Flash (Google AI Studio) |
| Database | PostgreSQL 16 |
| Cache | Redis 7 |
| ORM | SQLAlchemy 2.0 (async) |
| Migrations | Alembic |
| Email | Gmail API (OAuth2) |
| Logging | structlog (JSON in prod, colored in dev) |
| Container | Docker + Docker Compose |

---

## Project Structure

```
opsAgent-AI/
├── .env.example                  # Environment variable template
├── docker-compose.yml            # PostgreSQL + Redis + App
├── Makefile                      # Shortcuts: make up, migrate, logs, etc.
└── backend/
    ├── Dockerfile
    ├── pyproject.toml
    ├── alembic.ini
    ├── alembic/
    │   └── versions/
    │       └── 001_initial_schema.py
    ├── credentials/
    │   ├── gmail_credentials.json  # OAuth2 client (never commit)
    │   └── gmail_token.json        # OAuth2 token (never commit)
    ├── scripts/
    │   └── gmail_auth.py           # One-time Gmail OAuth2 setup
    └── app/
        ├── main.py
        ├── api/v1/
        │   ├── health.py           # /health, /health/ready
        │   ├── agent.py            # /agent/chat
        │   └── gmail.py            # /gmail/poll, /gmail/status
        ├── agents/
        │   ├── coordinator.py      # General intent parsing
        │   └── email_agent.py      # Email-specific parsing
        ├── prompts/
        │   ├── coordinator.py
        │   └── email_agent.py
        ├── workflows/
        │   └── email_workflow.py   # parse → save → reply → audit
        ├── tools/
        │   └── gmail_tool.py       # Async Gmail wrapper
        ├── integrations/
        │   └── gmail_client.py     # Raw Gmail API client
        ├── tasks/
        │   └── email_poller.py     # Background 60s polling loop
        ├── services/
        │   ├── request_service.py
        │   └── audit_service.py
        ├── models/
        │   ├── user.py
        │   ├── request.py
        │   ├── approval.py
        │   ├── audit_log.py
        │   └── conversation.py
        ├── schemas/
        │   ├── agent.py
        │   └── common.py
        ├── core/
        │   ├── config.py           # Pydantic Settings
        │   ├── middleware.py       # Request ID injection
        │   └── dependencies.py    # FastAPI DI
        └── utils/
            └── logging.py
```

---

## Database Schema

| Table | Purpose |
|---|---|
| `users` | Requester and approver registry |
| `requests` | Every incoming ops request with parsed intent (JSONB) |
| `approvals` | Approval decisions with signed tokens (Phase 3+) |
| `audit_logs` | Append-only, immutable record of every action |
| `conversations` | LLM conversation history with token usage per message |

---

## Local Setup

### Prerequisites
- Docker (with `docker compose` v2)
- A [Google AI Studio](https://aistudio.google.com/app/apikey) API key for Gemini

### 1. Clone and configure

```bash
git clone <repo>
cd opsAgent-AI
cp .env.example .env
```

Edit `.env` and set:
```env
GOOGLE_API_KEY=your-gemini-api-key
```

### 2. Start everything

```bash
make fresh
# Runs: docker compose down -v → build → up → migrate
```

### 3. Verify

```bash
curl http://localhost:8000/api/v1/health
# {"success": true, "message": "OpsPilot AI is running"}

curl http://localhost:8000/api/v1/health/ready
# {"status": "ready", "checks": {"database": "ok", "redis": "ok"}}
```

### 4. Test the agent

```bash
curl -X POST http://localhost:8000/api/v1/agent/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "I need write access to payments-service repo",
    "requester_email": "john@company.com"
  }'
```

**Response:**
```json
{
  "request_id": "01KVZ5AK...",
  "session_id": "...",
  "message": "John requires write access to payments-service repository.",
  "parsed_intent": {
    "intent_type": "access_request",
    "confidence": 0.95,
    "entities": {
      "repository": "payments-service",
      "role": "write"
    },
    "routing_suggestion": "access_agent",
    "requires_approval": true,
    "summary": "John requires write access to payments-service repository."
  },
  "token_usage": {
    "input_tokens": 488,
    "output_tokens": 248,
    "total_tokens": 736,
    "cost_usd": 0.000111
  }
}
```

---

## Gmail Integration Setup

### Prerequisites
- Gmail API enabled in GCP Console
- OAuth2 Desktop app credentials created and downloaded

### Step 1 — Enable Gmail API
GCP Console → APIs & Services → Library → Gmail API → Enable

### Step 2 — Create OAuth2 Credentials
1. Google Auth Platform → Clients → Create Client
2. Application type: **Desktop app** → Name: `OpsPilot AI`
3. Download JSON → rename to `gmail_credentials.json`
4. Place at `backend/credentials/gmail_credentials.json`

### Step 3 — Configure OAuth Consent Screen
Google Auth Platform → Audience → User type: **External**
Add your email as a test user under "Test users"

### Step 4 — Run the one-time auth script

```bash
docker compose run --rm --no-deps -p 8080:8080 app python scripts/gmail_auth.py
```

- A URL is printed → open in browser
- Sign in with your Gmail account → grant access
- Browser redirects to `localhost:8080` → auth completes automatically
- Token saved to `backend/credentials/gmail_token.json`

### Step 5 — Enable polling

Add to `.env`:
```env
GMAIL_POLLING_ENABLED=true
GMAIL_POLLING_INTERVAL_SECONDS=60
```

Restart:
```bash
docker compose up -d
```

### Step 6 — Test

```bash
# Manual trigger (no waiting 60s)
curl -X POST http://localhost:8000/api/v1/gmail/poll

# Check Gmail connection status
curl http://localhost:8000/api/v1/gmail/status
```

**What happens when the poll runs:**
1. Gmail API checks for unread emails in inbox
2. Email Agent (Gemini) parses subject + body → extracts intent
3. Request saved to DB with full audit trail
4. Acknowledgment reply sent to sender with Request ID
5. Email marked as read

**Triggering options:**
- `POST /api/v1/gmail/poll` — call manually anytime
- GCP Cloud Scheduler → calls `/gmail/poll` on a schedule (e.g., every 6 hours)
- Future: Gmail Push Notifications via Pub/Sub (instant, no polling at all)

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/health` | Liveness check |
| GET | `/api/v1/health/ready` | Readiness check (DB + Redis) |
| POST | `/api/v1/agent/chat` | Parse intent from any message |
| GET | `/api/v1/gmail/status` | Gmail connection status |
| POST | `/api/v1/gmail/poll` | Manually trigger one poll cycle |

Interactive docs available at `http://localhost:8000/docs`

---

## Common Commands

```bash
make up          # Start all services
make down        # Stop all services
make build       # Rebuild Docker image
make migrate     # Run Alembic migrations
make logs        # Tail app logs
make shell       # Bash inside app container
make test        # Run test suite
make fresh       # Full reset: wipe DB, rebuild, remigrate
```

---

## Roadmap

| Phase | Status | Description |
|---|---|---|
| 1 | ✅ Done | Foundation — FastAPI, DB, Agno, Gemini, audit logging |
| 2 | ✅ Done | Gmail Agent — email polling, intent parsing, acknowledgments |
| 3 | Planned | Access Management — GitHub repos, GCP IAM, approval workflow |
| 4 | Planned | Kubernetes Agent — pod inspection, log analysis, failure diagnosis |
| 5 | Planned | Incident Investigation — correlate Prometheus, K8s, DB, Redis |
| 6 | Planned | Terraform Agent — plan summarization, risk analysis |
| 7 | Planned | CI/CD Agent — explain deployment failures |
| 8 | Planned | FinOps Agent — cost optimization recommendations |
| 9 | Planned | React Dashboard — requests, approvals, audit logs, health |

---

## Security Notes

- The LLM never holds admin credentials
- The LLM never directly calls GitHub, Kubernetes, or any infrastructure API
- All privileged actions go through: `LLM parse → workflow validate → policy check → approval → tool execute → audit log`
- Gmail and Gemini credentials stored in `backend/credentials/` — excluded from git
- Audit logs are append-only (no `updated_at` column, no update permissions)
