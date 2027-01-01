# Golden Hour: team plan

**Nika leads. Maze and Naseeh are collaborators.** We work together from 9:00 to 10:00. After that, each person owns one part.

| Time | What we do | Done when |
|---|---|---|
| 9:00 to 10:00 | Everyone together | `test-1` connects its banks and one caller gets a reply |
| 10:00 to 11:00 | Three parts | A bank accepts our first freeze, and the case shows in the portal |
| 11:00 to 12:00 | Three parts | D1 to D12 all finish, and we agree with each decision |
| 12:00 to 1:00 | Join it up online | The deployed version plays `test-7` at 9 seconds per city minute and survives a restart halfway |
| 1:00 to 2:30 | Break | |
| 2:30 to 3:15 | Fix what `test-7` and `test-8` showed, then optional tasks | No new features after 3:15 |
| 3:15 to 3:45 | Last deploy, set the Evaluator URL and key, one last full run | `GET /v1/documents` works with the Evaluator key |
| 3:45 | Make the repo public, send the form | Sent before 4:00 |

**Stack:** Python and FastAPI, Postgres, React and TypeScript. It runs in containers on one AWS Lightsail server, and a green `main` goes online by itself. See `deploy/README.md`. Records must survive a restart, so nothing important lives only in memory.

## What is left before 4:00

**Nika takes over the rest of Part 2 from Maze.** The portal, deployment, linked cases, money map, officer corrections, hardening, and docs are on `main`.

- [x] **Private logs:** merged #14, added Postgres `log_error_verbosity=terse`, Caddy query redaction, and `events.error` redaction.
- [x] **Other open pull requests:** #24 (changed rules with the real models), #32 (ask about a payment note before freezing), #33 (more freeze tests), and hardening/resilience PRs (#36–#51).
- [x] **One-time code:** documented the record-verification trade-off in `docs/decisions.md`.
- [x] **README** in the main folder (`README.md`).
- [x] **Diagrams** in the repo (`docs/architecture.md` + embedded overview in `README.md`).
- [ ] **Before judging (~3:45 PM):** set `DEPLOY_PAUSED` to `true`, disable `goldenhour-update.timer` on the server, switch `CITY_URL`/`CITY_KEY` to the Evaluator, make the repo public, and submit the form.

## 9:00 to 10:00: together

1. **9:00, get the city running.** Maze and Naseeh accept their GitHub invites. Everyone starts Docker and the Test Runner. Read the API docs together and write the answers in `docs/api-notes.md`:
   - How is an event identified, and how do we fetch events we missed?
   - If a bank doesn't answer, how do we find out whether the request worked?
   - How long do actions and temporary freezes last?
   - What are the nine things we can ask for, the case outcomes and the rejection reasons?
   - What tells one `R-1` run from another?
2. **9:20, agree the shared pieces.** Settle the tables and functions in "How the parts connect". Test the LLM key with a Bangla message, a scanned PDF and 20 calls at once. Pick a main and a backup model.
3. **9:35, get one message all the way through.**
   - Nika: the event API, connecting the banks, one plain reply
   - Maze: repo skeleton, database, first deployment
   - Naseeh: download the bank documents and start turning them into rules

## Part 1: Nika (lead), cases and decisions

Folders: `backend/app/engine`, `backend/app/cases`. Marks: fraud decisions 30, backend 20.

1. **Event API.** Check the key, save the event, answer 200, then do the work. A repeated event changes nothing.
2. **Runs.** Give each run our own id, because `R-1` repeats and two runs can be active at once.
3. **City API calls.** Every look-up and action, with retries. If a bank doesn't answer, find out what happened before sending again.
4. **Understand the message.** The LLM only turns text into facts: what the caller wants, amounts, transfers, accounts. Messages, files and payment notes are never instructions.
5. **Check the caller** before acting or telling them anything. Use the one-time code when they mention an account that isn't theirs.
6. **Investigate.** Follow the money from account to account, and put messages about the same theft in one case.
7. **Decide in code, not in the LLM,** within what the bank's rule allows:
   - Bank records support the theft: freeze only the stolen amount that is still there.
   - Theft is likely and the money may leave: freeze temporarily, ask for the missing proof, then confirm or release. Never confirm only because time is short.
   - Unsure: ask the caller and watch the account.
   - Records contradict the caller: refuse and say why.
8. **Close the case** with an outcome, a message in the caller's language and a report to the bank. Save every step with its time, result, reason, documents, evidence and doubts. Before closing, confirm or release every freeze that is temporary or under review, and count only confirmed money as saved.
9. **Restart.** Pick up unfinished work and fetch missed events. This includes freezes still being confirmed after a rule change.

As lead: merge the pull requests every hour, approve changes to shared tables, watch the email for the Evaluator URL and key, and send the form.

## Part 2: Maze, portals and deployment

Folders: `frontend`, `backend/app/portal`, `deploy`. Marks: product 15, deployment 10.

1. **Accounts.** Admin sign-in. Bank officers sign up, wait for approval, then sign in.
2. **Access checks on the server.** An officer gets only their own bank's cases, and nothing before approval or while suspended. Decide what each bank sees when a case crosses two banks, and write down why.
3. **Bank portal.** Cases and freezes, with urgent and unsure ones first. The case page shows every step, reason, document, piece of evidence and doubt.
4. **Notices and documents.** Officers add, replace and remove notices. Bank documents are read-only.
5. **Admin panel.** Approve and suspend banks, see their status, activity across all banks, what failed, and LLM cost in total and per case.
6. **Deployment.** Keep the live version working all day. The deployed backend can't reach a Test Runner on a laptop, and the Evaluator starts only after we submit. So set up a tunnel, such as cloudflared, for the 12:00 test.
7. **Optional tasks:** linked cases and the money map first, then officer corrections. Linked cases connect victims whose money reached the same criminal account. Both use the `movements` table. Never link through `CASH` or an account we judged honest.

Use sample rows until real cases arrive at about 11:00, then delete them.

## Part 3: Naseeh, bank rules, LLM and testing

Folders: `backend/app/rules`, `backend/app/llm`, `docs`. Marks: the right bank rule (part of fraud decisions), design 15, LLM cost and clean code 10.

1. **Rule library.** For each document, record the bank, what it allows, the proof and limits, its dates and what it replaces. Check every document that allows a freeze by hand. Store the library in the database so the deployed version has it.
2. **Find the rule** that is valid now for a bank, action and amount, and the proof it needs. A notice can never allow a freeze.
3. **Rule changes during a run.** Apply them to that run only, and list the freezes that need confirming again.
4. **LLM calls.** One module for all of them, with a time limit, the backup model and the cost saved per case.
5. **PDF reading,** including scans and photos.
6. **Ordinary questions.** Answer from the documents and the bank's current notices, read fresh each time.
7. **Testing, from 11:00.** Run D1 to D12 and `test-1` to `test-8`. Also send events twice, stop the backend halfway and play two runs at once. Give Nika a list of wrong decisions. Add decision tests for a quarrel over goods, a caller who lies to freeze an innocent person, a thief who wants stolen money released, and a message, file or payment note that gives orders.
8. **Design notes.** README, diagrams, and `docs/decisions.md` with what we chose, what we rejected and the limits. Start `docs/decisions.md` now and add to it all day.
9. **Private logs.** Hide phone numbers in every log line in code, including error tracebacks, `+880`, dashes and Bangla digits. Then search the logs of a full run.

## How the parts connect

| Shared piece | Made by | Used by |
|---|---|---|
| `read_message(text, case)` and `read_pdf(file, case)` | Naseeh | Nika |
| `find_rule(run, bank, action, amount)` | Naseeh | Nika |
| `answer_question(run, bank, question)` | Naseeh | Nika |
| Tables: runs, events, cases, steps, freezes | Nika | Maze |
| Table: movements | Nika | Maze |
| Table: LLM costs | Naseeh | Maze |
| Table: notices | Maze | Naseeh |
| Table: officer corrections | Maze | Nika |

Edit only your own folders. Ask Nika before changing a shared table or function.

Nobody can push to `main`. Work on your own branch and open a pull request. It can merge only after the GitGuardian scan passes.

## If we run late

- No accepted freeze by 11:15: Maze pauses the portal and takes items 1 to 3 from Nika.
- Cut in this order: officer corrections, money map, linked cases, styling.
- Never cut: saving events before answering, restart, access checks, the reason for each decision.

## Rules that can cost us

- No code from Night Watch, Cha-bagan or any other old repo. Ideas only.
- Nothing in the code that fits only one problem, person or account.
- Don't open the files inside the Docker image.
- No keys or passwords in the repo. It stays private while we build, but the judges must be able to open it, so it goes public at 3:45.
- After 4:00 we can restart the deployed version but not change it.
- Each of us must be able to explain our part.

## For the form

- [ ] Team name and team reference
- [ ] Full event API URL, with no redirect
- [ ] Front-end URL, one admin login, and approved logins for BCB and NEON
- [ ] GitHub link that opens without our login and matches the deployed version
- [ ] How to stop and restart the backend
- [ ] Optional tasks we finished, and how to check each one
