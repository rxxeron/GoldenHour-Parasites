# Golden Hour

An automated fraud-response and case-management platform built for **Byte City — Mission 02 (RUET)** by team **Parasites**.

Five banks subscribe to Golden Hour. When a customer writes in **Bangla, Banglish, or English** (optionally attaching receipts or police reports as PDFs/scans), Golden Hour extracts the facts, verifies them against bank records, follows stolen funds across banks, requests freezes strictly within each bank's active rules, and records every step, source document, evidence item, and doubt for bank officers and admins.

## Architecture at a glance

```mermaid
flowchart LR
    City["Byte City / Evaluator"] -->|"POST /events (Bearer key)"| Caddy["Caddy (HTTPS + SPA)"]
    Users["Admins & Bank Officers"] -->|"HTTPS Portal"| Caddy
    Caddy -->|"Reverse proxy"| API["FastAPI Backend<br/>(Event API + Portal API + Worker)"]
    Caddy -->|"Static SPA"| SPA["React + TypeScript Portal"]
    API <-->|"asyncpg pool"| DB[("PostgreSQL 17")]
    API -->|"City API calls & catch-up"| City
    API -->|"Fact extraction / Scans / Q&A"| LLM["LLM Chain<br/>Gemini 3.5 Flash-Lite → DeepSeek V4.1 Flash → Helium<br/>Gemma 4 26B (scan cross-check) · Decision 2 (advisor)"]
    Team["Team Monitor (read-only)"] -->|"SQL + Caddy logs"| DB
```

See [docs/architecture.md](docs/architecture.md) for full system, event-recovery, fraud-decision, and cross-bank privacy diagrams, and [docs/decisions.md](docs/decisions.md) for design trade-offs and measured results.

## Repository layout

| Path | Description |
|---|---|
| [`backend/`](backend/README.md) | FastAPI event API (`POST /events`), crash-safe background worker, fraud investigation engine, bank rules, LLM client & cost tracking, and portal API |
| [`frontend/`](frontend/README.md) | React + TypeScript bank portal and admin panel (cases, freezes, linked cases, money map, officer corrections, notices, documents, costs) |
| [`deploy/`](deploy/README.md) | Docker Compose stack (Caddy, backend, Postgres, read-only team monitor), auto-update script, and server operations guide |
| [`team/`](team/) | Read-only live ops dashboard (request success rates, live logs, AI costs, case status) |
| [`docs/architecture.md`](docs/architecture.md) | System, recovery, decision pipeline, and privacy diagrams |
| [`docs/decisions.md`](docs/decisions.md) | Design decisions, rejected alternatives, measurements, and known limits |
| [`PLAN.md`](PLAN.md) | Team plan and checklist |

## Quick start (local)

Prerequisites: Docker, [uv](https://docs.astral.sh/uv/), and Node.js.

1. Start the local Test Runner and Postgres:

   ```bash
   docker run -d --name byte-city -p 127.0.0.1:12027:12027 --add-host=host.docker.internal:host-gateway naim145/byte-city-test-runner
   docker run -d --name goldenhour-db -p 127.0.0.1:5434:5432 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=goldenhour postgres:17-alpine
   ```

2. Configure `backend/.env` from `backend/.env.example` (`CITY_URL`, `CITY_KEY`, `GEMINI_API_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and optional Modal backup settings).
3. Start the backend:

   ```bash
   cd backend
   uv run uvicorn app.main:app --host 0.0.0.0 --port 9000
   ```

4. Start the frontend:

   ```bash
   cd frontend
   npm ci
   npm run dev
   ```

5. Run tests and checks:

   ```bash
   cd backend && uv run ruff check . && uv run pytest
   cd frontend && npm run check && npm run build
   ```

## Operating the live deployment

All four containers run on one AWS Lightsail host (`deploy/compose.yml`). From `deploy/` on the server:

| Action | Command |
|---|---|
| Stop the backend | `docker compose stop backend` |
| Start / restart the backend | `docker compose start backend` *(or `docker restart goldenhour-backend-1`)* |
| Follow backend logs | `docker compose logs -f backend` |
| Switch `CITY_URL` / `CITY_KEY` | Edit `deploy/.env`, then run `VERSION=$(cat .last-good) docker compose up -d` |
| Health & running commit | `GET /health` and `GET /version` |

On restart, the backend reloads unfinished cases from Postgres, replays idempotently using saved city-request results, and fetches any missed events via `events_after`.

## Optional tasks completed

- **Linked cases:** Cases within the same run whose stolen funds reach a shared non-`CASH` criminal/frozen account (never an honest account) are linked automatically. Sign in as an approved bank officer and open **Linked** in the top bar or the **Linked cases** panel inside a case.
- **Money map:** Every theft case renders a **Where the money went** hop-by-hop flow diagram with amounts, freeze status, and cross-bank account redaction.
- **Officer corrections:** Bank officers can record a correction on any assessment step under **What we did, step by step** and review all bank corrections under **Corrections**. Matching later cases apply the correction as a bounded advisory signal (never overriding strong evidence).
- **Private logs:** Backend log output strips phone numbers (`+880`, spaces/dashes, Bangla digits, invisible characters) before writing, validation errors never echo submitted inputs, and Postgres runs with `log_error_verbosity=terse`.
