# Golden Hour — Architecture Diagrams

## 1. System & Deployment Architecture

All components run in four Docker containers on a single AWS Lightsail host (`ap-southeast-2`, 4 GB RAM) behind Caddy with automatic HTTPS.

```mermaid
flowchart TB
    subgraph External["External Services"]
        City["Byte City / Evaluator API"]
        Gemini["Google Gemini API<br/>3.5 Flash-Lite · Gemma 4 26B<br/>Helium · Decision 2"]
        Modal["Modal Model API<br/>DeepSeek V4.1 Flash (text backup)"]
    end

    subgraph Users["Clients"]
        Admin["Admin Browser"]
        Officer["Bank Officer Browser"]
        Ops["Team Browser"]
    end

    subgraph Host["AWS Lightsail Host (Docker Compose)"]
        Caddy["web (Caddy)<br/>HTTPS · 2 MB body cap<br/>4s restart hold · gzip/zstd<br/>Static React SPA"]
        Backend["backend (FastAPI + single Uvicorn)<br/>/events · /health · /api/*<br/>In-process async Worker"]
        DB[("db (PostgreSQL 17)<br/>events · runs · cases · steps<br/>freezes · movements · rules<br/>llm_calls · portal_*<br/>log_error_verbosity=terse")]
        Team["team (Read-only Monitor)<br/>Live logs · success rates<br/>AI costs · case view"]
    end

    City -->|"POST /events"| Caddy
    Admin -->|"HTTPS"| Caddy
    Officer -->|"HTTPS"| Caddy
    Ops -->|"HTTPS (team.*)"| Caddy

    Caddy -->|"/events, /health, /api/*"| Backend
    Caddy -->|"team.*"| Team
    Backend <-->|"asyncpg (max 25)"| DB
    Team -->|"Read-only SQL + Caddy log vol"| DB
    Backend <-->|"City API + events_after"| City
    Backend -->|"Primary & scan cross-check"| Gemini
    Backend -->|"Fallback on refusal/error"| Modal
```

## 2. Event Intake & Crash-Safe Recovery

The city expects an acknowledgement within 5 seconds. `/events` verifies the bearer key, persists the event to Postgres, wakes the worker, and returns `200 OK` immediately.

```mermaid
sequenceDiagram
    participant City as Byte City
    participant API as POST /events
    participant DB as PostgreSQL
    participant Intake as Intake Catch-Up
    participant Worker as Async Worker

    City->>API: POST /events (Bearer CITY_KEY)
    API->>API: Constant-time key check (401 on mismatch)
    API->>DB: save_event() (idempotent on run_key + n)
    DB-->>API: (run, is_new)
    API->>Worker: wake() + signals.fire(run_key)
    API->>DB: last_event_before_a_gap(run_key)
    alt Gap detected
        API--)Intake: create_task(catch_up(run))
        Intake->>City: GET events_after(run_id, last_n)
        City-->>Intake: missed events
        Intake->>DB: save_event() for each missed event
        Intake->>Worker: wake()
    end
    API-->>City: 200 {"received": true}

    Note over Worker,DB: After a crash or restart, catch_up_all() fetches missed events<br/>and desk.resume() replays unfinished cases using saved city-call records.
```

## 3. Fraud Investigation & Decision Pipeline

LLMs extract structured facts and advise; deterministic Python code enforces bank rules, calculates freeze amounts, and calls the city API.

```mermaid
flowchart TD
    Msg["Incoming MESSAGE event"] --> Understand["LLM: read_message()<br/>+ read_pdf() with Gemma 4 26B scan check"]
    Understand --> Route{"Intent"}

    Route -->|"Ordinary question"| QA["answer_question()<br/>Active bank docs + current notices<br/>Code checks >=3-digit numbers"]
    QA --> ReplyQA["Reply to caller"]

    Route -->|"Release request"| Release["Verify freeze & claim<br/>(officer corrections excluded)"]
    Release --> Close

    Route -->|"Theft report"| Records["Fetch bank records & transfers<br/>(saved by name for idempotency)"]
    Records --> NoteCheck{"Payment carries<br/>a note?"}
    NoteCheck -->|"Yes"| AskNote["Ask caller about note<br/>Compare story vs note"]
    NoteCheck -->|"No"| Trace["Trace stolen funds across hops<br/>(stolen money leaves first)"]
    AskNote --> Trace

    Trace --> Assess["Score each destination account<br/>• Bank-record signals<br/>• Sibling-account cluster<br/>• Gemini Decision 2 (max 1 pt)<br/>• Officer correction (bounded)"]
    Assess --> Rule["find_rule(run, bank, action, amount)<br/>Respects active RULE_CHANGE overrides"]

    Rule --> Decide{"Code Decision"}
    Decide -->|"Strong evidence + rule allows"| Freeze["Request FREEZE<br/>(only remaining stolen amount)"]
    Decide -->|"Likely theft + money may leave"| TempFreeze["Temporary FREEZE + ask proof<br/>Renew before expiry; confirm or release"]
    Decide -->|"Unsure"| Watch["Ask caller & watch account"]
    Decide -->|"Contradicted by records"| Refuse["Refuse & explain why"]

    Freeze --> Close["Close case: confirm/release temp freezes,<br/>fixed-template reply in caller's language,<br/>bank report & full audit trail"]
    TempFreeze --> Close
    Watch --> Close
    Refuse --> Close
```

## 4. Portal Access Control & Cross-Bank Privacy

Every portal request re-reads the user's session, approval, and bank suspension state from Postgres on the server.

```mermaid
flowchart LR
    Req["Portal API Request"] --> Flood["Rate Limit<br/>(/sign-in, /sign-up)<br/>Per-IP + Per-Email + scrypt queue"]
    Req --> Auth["Cookie Session Lookup in DB<br/>(role, bank, approved, suspended)"]

    Auth -->|"role = ADMIN"| AdminRoutes["Admin Routes<br/>Approve officers · Suspend/restore banks<br/>Cross-bank activity, failures, money, LLM costs"]
    Auth -->|"role = OFFICER<br/>approved & not suspended"| BankRoutes["Bank Routes (scoped to officer.bank)"]
    Auth -->|"Unapproved / Suspended / Wrong role"| Deny["401 / 403"]

    BankRoutes --> CaseCheck{"Case relationship<br/>to officer.bank"}
    CaseCheck -->|"HOME bank"| FullView["Full case view<br/>Other banks' account IDs masked"]
    CaseCheck -->|"FREEZE_BANK"| MaskedView["Audit view: own freezes, steps, rules<br/>Home victim ID, caller text & report hidden"]
    CaseCheck -->|"Unrelated bank"| NotFound["404 Not Found"]
```
