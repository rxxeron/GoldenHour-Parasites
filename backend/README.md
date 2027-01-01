# Backend

Receives Byte City's events at `POST /events`, saves each one, answers 200, then does the work.

## Run it

You need Docker and [uv](https://docs.astral.sh/uv/).

1. Start the Test Runner and a local database:

   ```
   docker run -d --name byte-city -p 127.0.0.1:12027:12027 --add-host=host.docker.internal:host-gateway naim145/byte-city-test-runner
   docker run -d --name goldenhour-db -p 127.0.0.1:5434:5432 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=goldenhour postgres:17-alpine
   ```

2. Open http://localhost:12027 and register the team with the address `http://host.docker.internal:9000/events`.
3. Copy `.env.example` to `.env` and paste your key into `CITY_KEY`.
4. In this folder:

   ```
   uv run uvicorn app.main:app --host 0.0.0.0 --port 9000
   ```

5. On the dashboard, press "Check connection" and start `test-1`.

Tests: `uv run pytest`. They use their own database on the same server.

`GEMINI_API_KEY` in `.env` is Google's key for the LLM. `uv run python -m app.llm.check scan.pdf` tries it with real calls, which cost a few cents.

## Where things are

| Path | What it does |
|---|---|
| `app/engine/api.py` | The event API |
| `app/engine/intake.py` | Saves events, and fetches the ones we missed |
| `app/engine/worker.py` | Handles saved events, and tries failed ones again |
| `app/engine/city.py` | Requests to the city |
| `app/cases` | What we do with a message |
| `app/rules` | The bank rules, changes to them during a run, and the documents behind them |
| `app/llm` | Every LLM call with its cost, and reading messages and PDFs |
| `app/records.py` | Saves what we did and why |
| `app/db/schema.sql` | The shared tables |
