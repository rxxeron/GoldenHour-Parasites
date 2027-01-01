# API notes

From the Test Runner's docs. With your own Test Runner going, the full reference is at http://localhost:12027/API.md.

## Our five questions

**How is an event identified, and how do we fetch events we missed?**
By `run_id` and `n`, its number in the run. `GET /runs/{run}/inbox?after={n}` returns every later event in order. If we don't answer 200 within 5 seconds, the same event comes again every 5 seconds.

**If a bank doesn't answer, how do we find out whether the request worked?**

- `503 BANK_UNAVAILABLE`: it didn't happen. Send it again.
- `504 BANK_TIMEOUT`: it may have worked, and we get no action id. Send the same request again with the same `Idempotency-Key`. The docs say this works "if the bank recognises" the key, so for a freeze also check `LIST_REQUESTS` first.

**How long do things take?** Looking things up, replying, and opening or closing a case are immediate.

| Action | City minutes | Real seconds in judging |
|---|---:|---:|
| Watch an account, send a code, list requests | 1 | 9 |
| Release a freeze | 2 | 18 |
| Confirm a freeze | 3 | 27 |
| Ask the caller | 5 | 45 |
| Request a freeze | usually 6 | 54 |
| Get approval for a large freeze | 8 | 72 |

The API docs don't say how long a temporary freeze lasts. See the traps below.

**What can we ask for, how can a case end, and why can a bank refuse?**

- Ask for: `TRANSACTION_ID`, `AMOUNT_AND_TIME`, `RECIPIENT`, `PAYMENT_PROOF`, `ONE_TIME_CODE`, `RECENT_ACTIVITY`, `POLICE_REPORT`, `HOW_IT_HAPPENED`, `SOURCE_OF_MONEY`
- Outcomes: `RECOVERED`, `PARTIAL`, `LOST`, `REJECTED`, `DUPLICATE`, `RELEASED`, `RELEASE_REFUSED`
- Refusals: `BASIS_INVALID`, `EVIDENCE_MISSING`, `POLICE_REPORT_REQUIRED`, `OVER_LIMIT`, `WRONG_CHANNEL`, `DUPLICATE_REQUEST`, `INSUFFICIENT_BALANCE`, `FREEZE_ENDED`

**What tells one `R-1` run from another?**
Only the bank tokens in `BANK_JOINED`, which are new for every run. The key stays the same. Our database gives each run its own `run_key`, so use that and never `run_id` alone.

## Traps

- **A freeze that is still temporary or under review when the run ends doesn't count.** Confirm it in time.
- **Closing a case is final.** It also ends the case's watches, and it doesn't confirm a freeze. Confirm first, then close.
- **A bank can refuse a second freeze request** for the same account in the same case. The first one needs the right amount and evidence.
- **The first message is not a statement.** If a rule needs one, ask the caller something first. That takes 5 city minutes.
- **An account's id counts as evidence** only after we have looked that account up in this run.
- **Statements and police reports count** only in the case of the caller who gave them.
- **A bank that isn't connected** lists only tonight's transfers, without the other account. `GET /transfers/{ref}` does name both accounts, so we can still follow the money. We can also ask that bank for a freeze, but not send a one-time code.
- **A temporary freeze ended after 20 city minutes in our test,** although NB-C14 says 30. Renew it after 10. A renewal can come back with a new freeze id, so confirm that one.
- **Limits:** 10 requests a second for each run, 200 transfers in one answer, 5 to 30 minutes for a watch.

## For Maze

- The shared tables are in `backend/app/db/schema.sql`. `steps` holds what an officer reads in a case, and `events.error` shows what failed.
- The event API must answer within 5 seconds, and a redirect doesn't count as an answer.
- The bank documents are in the `documents` table (`backend/app/rules/schema.sql`), saved at the first start. `run_key` is empty for the library, and set for a document that came with a rule change in that run. Show a bank only its own documents and those from `CITY`: FC-02 comes from a made-up council.
- Each LLM call and its cost is in `llm_calls` (`backend/app/llm/schema.sql`). `case_key` is empty for work that belongs to no case.

## For Naseeh

- There are 97 documents: 76 as text and 21 as PDFs. The five banks wrote 89 of them. The Evaluator has the same ones.
- A document's `id` is what a freeze request sends as `basis`.
- For each rule we need: the evidence it asks for (trace, account check, statement, approval or police report), the most we can freeze in one request, when approval or a police report is needed, whether it wants `channel: "NIGHT"`, and how long a temporary freeze lasts.
