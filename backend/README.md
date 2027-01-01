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
3. Copy `.env.example` to `.env` and paste your keys into `CITY_KEY` and `GEMINI_API_KEY`. The Modal settings are optional. For the [portal](../frontend/README.md), choose an `ADMIN_EMAIL` and `ADMIN_PASSWORD` too.
4. In this folder:

   ```
   uv run uvicorn app.main:app --host 0.0.0.0 --port 9000
   ```

5. On the dashboard, press "Check connection" and start `test-1`.

Tests: `uv run pytest`. They use their own database on the same server.

## Try the models

`scripts/try_models.py` sends Gemini and our Modal model the same Bangla and Banglish messages, a scanned PDF and 20 calls at once. It makes real, paid calls.

1. Create the Modal model. It costs nothing until we call it, but a Modal plan's included credits don't cover it:

   ```
   modal workspace proxy-tokens create --name goldenhour
   modal workspace proxy-tokens allow <token id> main
   modal endpoint create --shared --name gh-deepseek --model deepseek-ai/DeepSeek-V4.1-Flash-1214
   modal endpoint info gh-deepseek
   ```

2. Put the address, the token and your Gemini key into `.env`. The names are in `.env.example`.
3. In this folder:

   ```
   uv run --script scripts/try_models.py
   ```

`uv run python -m scripts.try_questions` shows how the models answer a few ordinary questions. Start the backend once before, so that the bank documents are in the database.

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
| `app/portal/api.py` | The routes that the front end calls |
| `app/portal/access.py` | Who may call them |
| `app/portal/schema.sql` | Accounts, notices and officer corrections |
