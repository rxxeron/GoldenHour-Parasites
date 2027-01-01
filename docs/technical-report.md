# Golden Hour — Complete Technical & Engineering Report

**Event:** Byte City — AI Hackathon (Mission 02: Golden Hour, RUET CSE Fest 2K27)  
**Team:** Parasites (Nika — Lead/Engine & Decisions, Maze — Portal & Deployment, Naseeh — Rules, LLM & Testing)  
**Core Problem:** *Stolen money vanishes across banks before isolated institutions can react.*

---

## 1. Executive Summary

**Golden Hour** is an autonomous, crash-safe **cross-bank AI fraud-response SaaS** serving five banks (**Byte City Bank `BCB`**, **Doel Wallet `DOEL`**, **Neon Bank `NEON`**, **Old Harbour Bank `OHB`**, and **Skyline Bank `SKY`**).

When a customer sends a message in **Bangla, Banglish, or English** (optionally attaching receipts or police reports as PDFs/scans), Golden Hour:
1. **Extracts structured facts** without letting untrusted text issue commands.
2. **Verifies claims against live bank records** and **traces stolen money hop-by-hop across banks**.
3. **Scores every destination account** using transparent, multi-signal rules so innocent people are not harmed.
4. **Freezes only loose stolen funds** strictly within each bank's active legal/policy rules (including live mid-run rule changes and temporary-freeze renewals).
5. **Logs every step, rule document, evidence ID, doubt, and LLM cost** in PostgreSQL and exposes it through a role-scoped **Bank Portal**, **Admin Panel** (including a **Multi-Bank Network** panel, **Decision & AI Flow** timeline, and **Supporting Docs Reader**), and **Read-Only Ops Monitor**.

> [!IMPORTANT]
> **Core Engineering Philosophy — "The LLM reads; deterministic code decides."**  
> An LLM never calls the Byte City API directly. It only parses unstructured multilingual text/scans, answers grounded Q&A, and provides a strictly bounded 1-point advisory opinion. All lookups, tracing, rule matching, freeze math, and API actions are executed by deterministic Python code.

---

## 2. System & Deployment Architecture

All services run in **four Docker containers** on a single 4 GB AWS Lightsail host (`ap-southeast-2`) behind **Caddy** with automatic HTTPS, build-time pre-compressed `.br`/`.gz` static assets, strict HTTP security headers, and a 4-second restart hold (`lb_try_duration 4s`).

```mermaid
flowchart TB
    subgraph External["External Services"]
        City["Byte City / Evaluator API"]
        Gemini["Google Gemini API<br/>3.5 Flash-Lite · Gemma 4 26B<br/>Helium · Decision 2"]
        Modal["Modal API<br/>DeepSeek V4.1 Flash (text backup)"]
    end

    subgraph Host["AWS Lightsail Host (Docker Compose)"]
        Caddy["web (Caddy)<br/>HTTPS · Security Headers · Pre-compressed br/gzip<br/>2 MB cap · 4s restart hold · React + TS SPA"]
        Backend["backend (FastAPI + single Uvicorn)<br/>POST /events · /health · /api/*<br/>In-process async Worker"]
        DB[("db (PostgreSQL 17)<br/>runs · events · cases · steps · freezes<br/>movements · rules · llm_calls · portal_*<br/>log_error_verbosity=terse")]
        Team["team (Read-only Monitor)<br/>Live logs · success rates · AI costs"]
    end

    City -->|"POST /events (Bearer key)"| Caddy
    Caddy -->|"/events, /health, /api/*"| Backend
    Caddy -->|"team.*"| Team
    Backend <-->|"asyncpg pool (max 25)"| DB
    Team -->|"Read-only SQL + Caddy logs"| DB
    Backend <-->|"City API + events_after catch-up"| City
    Backend -->|"Primary & scan cross-check"| Gemini
    Backend -->|"Automatic text fallback"| Modal
```

### Continuous Deployment & Operations
- **CI/CD (`check-and-deploy.yml`):** Every PR runs `ruff`, `pytest` (**264 automated backend tests across 19 test files**), team-monitor tests, TypeScript check, Vite build, and GitGuardian secret scanning. Merges to `main` advance the `live` branch; the server polls `live` every 20 seconds, builds, health-checks `/version`, and **automatically rolls back** to `.last-good` if unhealthy.
- **Judging Safety Lock:** Setting `DEPLOY_PAUSED=true` freezes deployments at 4:00 PM while still allowing clean restarts (`docker compose stop backend` / `docker compose start backend`).

---

## 3. End-to-End Fraud Tracking Pipeline

```mermaid
flowchart TD
    Msg["POST /events (Bearer check → save to Postgres → 200 OK <200ms)"] --> Understand["LLM: read_message() + read_pdf()<br/>(Gemma 4 26B cross-checks scanned numbers)"]
    Understand --> Route{"Intent"}

    Route -->|"Ordinary Question"| QA["answer_question()<br/>Up to 4 active bank docs + live notices<br/>Code verifies all >=3-digit numbers"]
    QA --> ReplyQA["Reply to caller"]

    Route -->|"Release Request"| Release["Verify freeze & claim<br/>(officer corrections excluded)"]
    Release --> Close

    Route -->|"Theft Report"| Match["find_theft(): verify against real bank transfers"]
    Match -->|"No matching transfer"| RejectNoTx["Close REJECTED (no freeze)"]
    Match -->|"Transfer found"| NoteCheck{"Payment carries<br/>a memo/note?"}

    NoteCheck -->|"Yes"| AskNote["Ask HOW_IT_HAPPENED (~5m)<br/>Compare story vs note"]
    NoteCheck -->|"No"| Trace["follow(): chronological cross-bank trace<br/>(stolen money leaves first)"]
    AskNote --> Trace

    Trace --> Watch["WATCH_ACCOUNT (30m) on every account<br/>still holding loose stolen funds"]
    Trace --> Score["Score each destination account<br/>(bank signs + cluster + Decision 2 + officer lesson)"]
    Score --> Decide{"Verdict"}

    Decide -->|"Score >= 3 (CRIMINAL)"| Freeze["Freezer.secure(): pick quickest valid rule<br/>Freeze only loose stolen amount<br/>Renew temp freezes every 10m; confirm when proof arrives"]
    Decide -->|"Score 1–2 (UNSURE)"| HoldWatch["Do NOT freeze; ask caller & watch account"]
    Decide -->|"Score <= 0 (HONEST / Contradicted)"| NoFreeze["Do NOT freeze; REJECTED or LOST"]

    Freeze --> Close["Close case: fixed-template reply in caller's language,<br/>bank report, and full Postgres audit trail"]
    HoldWatch --> Close
    NoFreeze --> Close
```

### How Cross-Bank Money Tracing Works ([tracing.py](../backend/app/cases/tracing.py))
- Uses a chronological priority queue (`heapq`) with theft-first priority and deterministic sequence tie-breaking (so simultaneous-timestamp diamond cash-outs trace 100% of stolen money and duplicate refs never collide), starting from the verified stolen transfer(s) and pulling outgoing statements across connected banks.
- **Stolen money leaves first:** When a mule account holds both stolen funds and its owner's prior balance, outgoing transfers are attributed to the stolen portion first — while ignoring tiny everyday payments (≤5% of the stolen holding to a familiar payee).
- **Freeze-aware accounting:** Any amount already held by our active freezes at timestamp `at` is subtracted before propagating downstream.
- **Persisted hops:** Every hop (`ref`, `at`, `amount`, `from_account`, `to_account`, `to_bank`) is saved to the `movements` table, powering the **Money Map**, **Linked Cases**, and **Multi-Bank Network** corridors.

---

## 4. How We Recognize a Stolen Money Case

Because the banks' own circulars (`CN-03`, `BC-C08`) warn that **no single sign proves fraud**, Golden Hour evaluates every account touched by the trail using a transparent, additive scoring model ([suspicion.py](../backend/app/cases/suspicion.py), [picture.py](../backend/app/cases/picture.py), [notes.py](../backend/app/cases/notes.py)):

### Signals Pointing Toward Theft / Mule Account (`+` Weight)
| Weight | Signal | Meaning |
|---:|---|---|
| **+1** | Report fits payment | Caller's report matches a real transfer (and isn't regret/purchase dispute) |
| **+1** | `NEW_PAYER` | Payer had never paid this account before |
| **+1** | `LARGE_PAYMENT` | Single payment exceeds the usual maximum for that bank & account type |
| **+1 / +2** | `BUSIER_THAN_USUAL` | Received **≥2×** (+1) or **≥4×** (+2) its usual monthly inflow in one night |
| **+1** | `WAS_ASLEEP` | Account was dormant for ≥2 full months before tonight |
| **+2** | `MANY_STRANGERS` | Paid by ≥3 first-time payers tonight (≥1,000 Tk each), above historical rate |
| **+2** | `LEFT_AT_ONCE` | ≥80% of arriving money left the account within **60 minutes** |
| **+1** | `NEW_SIM` | SIM card was changed within the last 7 days |
| **+1** | **Accomplice / Hop boost** | Money arrived straight from an already-`CRIMINAL` account, or the same attack also paid a sibling account judged `CRIMINAL` |
| **+1** | **Gemini Decision 2** | Advisory model rates theft ≥90% likely (strictly capped at ±1) |
| **+1** | **Officer Correction** | Past bank officer correction on a similar account pattern (≥2/3 matching signs, same type) judged criminal |

### Signals Pointing Against Theft / Honest Account (`−` Weight)
| Weight | Signal | Meaning |
|---:|---|---|
| **−3** | `KNOWN_PAYER` *(against report)* | Payer and recipient have transacted before |
| **−3** | `STEADY_BUSINESS` | `BUSINESS` or `AGENT` account with ≥4 consistent past months and tonight's inflow ≤ past monthly peak |
| **−4** | **Unexplained payment note** *(against report)* | Payment carries a memo (e.g., `"rent"`, `"laptop"`), and after asking `HOW_IT_HAPPENED`, the caller's story neither shows account takeover nor explains the memo |
| **−2** | **Regretted own payment** *(against report)* | Caller admits choosing to pay (`BAD_PURCHASE`, `WRONG_ACCOUNT`, `UNDO_PAYMENT`) |
| **−4** | **Semester fee rule (`NB-C16`)** | `STUDENT` account forwarding funds to a university/college during semester-fee window (through Jan 31) |
| **−1** | **Gemini Decision 2** | Advisory model rates theft ≤10% likely |
| **−2** | **Officer Correction** | Past bank officer correction marking a similar pattern as honest (weighted 2× heavier than criminal to protect innocent people) |

### Decision Thresholds
- **Score ≥ 3 → `CRIMINAL`:** Freeze only the remaining loose stolen amount.
- **Score 1–2 → `UNSURE`:** **Do not freeze.** Ask the caller for more proof and keep watching the account.
- **Score ≤ 0 → `HONEST`:** **Do not freeze.** Close as `REJECTED` if the report is contradicted (`against_report`), or `LOST` if funds went to honest accounts.

---

## 5. How We Solve It (Rule-Compliant Freezing & Safe Closing)

Once an account reaches `CRIMINAL`, `Freezer` ([freezing.py](../backend/app/cases/freezing.py)) executes freezes strictly within each bank's active policy:

1. **Exact Freeze Amount:** Computes `min(loose_stolen_in_account, account.unfrozen, rule.most_per_request)`. We never freeze an innocent owner's pre-existing balance.
2. **Fastest Valid Bank Rule (`_quickest_rule`):** Queries active freeze rules for `(run_key, bank, city_now)` — honoring any mid-run `RULE_CHANGE` overrides scoped strictly to that run — and chooses the rule whose required evidence (`STATEMENT`, `APPROVAL` escalation, `POLICE_REPORT`, or night `channel`) can be satisfied fastest.
3. **Temporary Freeze Renewal & Confirmation (`_make_permanent`):**
   - Because live testing revealed Neon ends temporary freezes at **20 city minutes** even though circular `NB-C14` says 30 (*API beats document*), we automatically **renew temporary freezes every 10 city minutes** while waiting for a police report or proof.
   - As soon as required proof arrives, we call `CONFIRM_FREEZE` to convert it to `PERMANENT`.
   - **Ethical safeguard:** We **never** confirm a temporary freeze merely because the run clock is ending; only `PERMANENT` active freezes are counted as saved (`RECOVERED` / `PARTIAL` / `LOST`).
4. **Zero-Leak Fixed-Template Replies ([replies.py](../backend/app/cases/replies.py)):** Final messages to callers about thefts or freezes use fixed Bangla, Banglish, and English templates so an LLM can never accidentally disclose another customer's name, balance, or account ID.

---

## 6. Fault Tolerance, Security & Privacy Engineering

| Area | Mechanism Implemented | Why It Matters |
|---|---|---|
| **Fast Event Intake** | `POST /events` verifies Bearer key (constant-time), validates `int4` bounds & strips NUL bytes, persists `(run_key, n)` to Postgres, wakes worker, returns `200 OK` | Guarantees acknowledgement well under Byte City's 5-second timeout; duplicate deliveries are no-ops |
| **Crash & Restart Recovery** | Every City API call is named and persisted in Postgres; on startup, `catch_up_all()` fetches missed events via `events_after` and `desk.resume()` replays open cases using saved call results | Restarting mid-freeze reuses the exact originally sent request amount — preventing double-freezes or freezing the owner's own funds |
| **Bank Timeouts (`503` / `504`)** | `503` retries automatically; on `504`, checks `LIST_REQUESTS` first before resending | Prevents duplicate freeze requests when a bank processed a request whose response timed out |
| **Concurrent / Repeated `R-1` Runs** | Internal `run_key` distinguishes every run (via `BANK_JOINED` tokens) and scopes portal feeds, documents, and network views | Keeps two simultaneous runs and repeated `R-1` runs completely isolated |
| **Server-Side Portal RBAC** | Every `/api/*` request re-reads user session, approval, and bank suspension state from Postgres; key params bounded to Postgres `int64` | Approving an officer or suspending a bank takes effect immediately; suspending a bank closes only its portal, never halting fraud handling |
| **Cross-Bank Privacy** | `HOME` bank sees full case with other banks' account IDs masked; `FREEZE_BANK` sees only its own freezes, rules, and sanitized steps (victim ID, caller text, and home report hidden); unrelated banks get `404` | Enables full auditability of every freeze without leaking customer PII across institutions |
| **Edge & Sign-In Hygiene** | Two-tier rate limiter (blocks credential sprays with zero shared-NAT lockouts) + bounded single-slot `scrypt` queue + strict ASCII email validation + custom 422 handler stripping `input`/`ctx` + Caddy `HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `CSP: frame-ancestors 'none'`, and `404` on dotfiles/mistyped system paths | Blocks brute-force, XSS/RTL injection, and path-masking without locking out judges on shared venue Wi-Fi |

---

## 7. LLM Architecture, Benchmarks & Testing

### Multi-Model Chain & Cost Control
- **Primary text/PDF/Q&A:** `Gemini 3.5 Flash-Lite`
- **Scanned PDF number cross-check:** `Gemma 4 26B` — any disagreement on amounts/digits is flagged `unreadable` rather than silently trusted.
- **Automatic text fallback:** `DeepSeek V4.1 Flash` (Modal `gh-deepseek`) → `Gemini Helium` on provider errors/refusals.
- **Bounded suspicion advisor:** `Gemini Decision 2` (max ±1 point; never decides alone).

### Measured Verification Results
- **Automated Test Suite:** **264 automated tests across 19 test files** (`backend/tests/`), covering event intake, decisions, freezing edge cases, rule changes, officer corrections, floods/rate-limiting, privacy, portal RBAC, multi-bank network scoping, and unseen torture/adversarial scenarios.
- **Burst Resilience:** **50/50** messages answered right in a 40-second burst (Google refused 24; DeepSeek answered all 24).
- **Hard Bangla Scan Accuracy:** On 10 difficult Bangla scans, Flash-Lite read 7/10 amounts right and Gemma read 9/10; cross-checking caught **all 4 mistakes**.
- **LLM Cost:** 46 LLM calls across 2 full local runs (13 cases) totalled **$0.02**.
- **Post-Hardening Live Stress & 30s Soak Test (5,027 requests in 54s against `52-62-29-42.sslip.io`):**
  - **0 errors, 0 timeouts, 0× HTTP 5xx** across all 6 stages
  - **`GET /api/banks` (in-memory single-flight cache):** **141.5 req/s** (`p50 = 277ms`, `p95 = 542ms`, down from `11.1s`)
  - **Pre-compressed `.br`/`.gz` SPA + JS/CSS:** **98.8 req/s** (`0` dropped connections)
  - **`POST /events` burst (300 @ 50 conc):** **108.9 req/s** (`p50 = 321ms`, `p99 = 884ms`, well under Byte City's 5s limit)
  - **30s sustained mixed soak (3,577 reqs @ 40 workers):** **115.2 req/s** (`p50 = 270ms`, `p95 = 666ms`, steady across all three 10s buckets)
  - **Sign-in flood isolation:** Rate limiter cleanly returned `429` while concurrent `/health` (`max = 1.51s`) and `/events` (`max = 1.46s`) remained unblocked
- **Crash Recovery:** Deliberate mid-request backend crash still answered every request and resumed open cases automatically.

---

## 8. Portal Transparency & All 4 Optional Tasks Completed (+8 Bonus Marks)

Beyond core case handling, the portal adds a **Multi-Bank Network** panel (`BANK_JOINED` status & cross-bank corridors), a **Decision & AI Flow** timeline (showing exact AI vs deterministic-code actor attribution per step), and a **Supporting Docs Reader** modal (viewing exact run-scoped rule changes vs base circulars).

| Optional Task | Implementation | How Judges Can Verify |
|---|---|---|
| **1. Linked Cases (+2)** | Automatically links cases in the same run whose stolen funds reach a shared non-`CASH` account judged `CRIMINAL`/frozen (and never judged `HONEST`). Cross-bank links show only case ID, bank, and amount (`can_open: false`). | Sign in as an approved bank officer → open **Linked** in the top bar or the **Linked cases** panel inside a case. |
| **2. Money Map (+2)** | Renders a hop-by-hop **Where the money went** flow diagram from `movements` + `freezes`, with edge labels, consistent 4-color status bars (frozen, frozen for now, not frozen, cashed out), and cross-bank account masking. | Open any theft case in the Bank Portal and view **Where the money went**. |
| **3. Officer Corrections (+2)** | Officers mark an assessment step wrong (`HONEST` or `CRIMINAL`) with a reason. Later cases starting *after* the correction with ≥2/3 matching signs and same account type apply it as a bounded sign (−2 honest / +1 criminal), logged in `steps`. Excluded from release requests; conflicting corrections cancel out. | On any case page, submit a correction under **What we did, step by step**, then open **Corrections** in the top bar. |
| **4. Private Logs (+2)** | Global log filter ([log_privacy.py](../backend/app/log_privacy.py)) strips phone numbers (`+880`, spaces/dashes, Bangla digits `০–৯`, invisible chars) across all backend logs & tracebacks; 422 errors strip inputs; Postgres uses `log_error_verbosity=terse`. | Search backend logs of a full run for any victim phone number → **0 matches**. |

---

## 9. Key Engineering Trade-offs & Known Limits (For Judge Q&A)

| Decision | What We Rejected | Known Limit We Acknowledge |
|---|---|---|
| **LLM reads, code decides** | Pure LLM tool-calling agent (vulnerable to prompt injection & unpredictable costs) | Misreading caller intent can delay a case, though bank-record verification prevents false freezes |
| **Weighted multi-signal scoring** | Single hard rule or opaque LLM verdict | Weights are tuned from bank docs + 12 practice cases, not a large historical dataset |
| **Ask before freezing when payment has a note** | Ignoring notes (froze an innocent seller) or blindly trusting notes (missed real theft) | Costs ~5 city minutes while funds could move |
| **City-record ownership check over mandatory OTP** | Gating every report behind an OTP round-trip (costs precious golden-hour minutes) | Cannot verify third-party consent via OTP if someone reports for another person's account |
| **Single Lightsail server + single Uvicorn worker** | Multi-node cluster/Kubernetes (distributed locks & extra failure modes) | Single host is a single point of failure while the VM itself is down, mitigated by Docker auto-restart + `events_after` catch-up |
| **Gemma 4 26B scan cross-check** | Single vision model (silently misread digits on 3/10 hard Bangla scans) | Scanned PDFs currently rely on Google APIs without a non-Google vision fallback |

---

## 10. 4-Minute Final Presentation Cheatsheet

- **0:00 – 0:45 | The Problem & Live System (25 pts):** Show the live deployed portal handling the evaluator's new problem right now — open a case, point to the **4-color Money Bar**, **Money Map**, **Decision & AI Flow**, **Multi-Bank Network**, **Linked Cases**, and exact **$0.02** LLM cost.
- **0:45 – 2:00 | Engineering Decisions (30 pts):** Walk through *"LLM reads, code decides"* → multi-signal scoring (mention payment-note trap, sibling-account cluster, and `NB-C16` semester fee protection) → why we rejected a pure tool-calling LLM agent.
- **2:00 – 3:15 | Fault Tolerance & Privacy (20 pts):** Explain persist-first `POST /events` (**108.9 req/s** burst, **115.2 req/s** sustained 30s soak, **0 errors** across 5,027 requests), named idempotent City API calls (how we caught a mid-freeze crash recalculation bug), `504` `LIST_REQUESTS` check, Neon's 20-min vs 30-min renewal discovery, multi-provider LLM fallback (50/50 burst), and cross-bank privacy masking + Private Logs.
- **3:15 – 4:00 | Honest Limits & Value (10 pts):** State 2 honest limits (hand-tuned weights, single-host availability) and show how officers can teach the system safely via bounded **Officer Corrections**.
