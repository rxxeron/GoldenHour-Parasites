# Design decisions

What we chose, what we rejected, and where the design stops. Each part owner adds their own.

## The LLM reads, code decides

**Chosen:** A model turns messages and files into facts, such as "20,000 Tk, tricked by phone". Code looks those facts up in the bank's records and decides. A model never calls the city's API.

**Rejected:** An agent that picks its own tools. A caller can write anything, and one message with a hidden order could then freeze an innocent person's money. It would also cost more and decide differently each time.

**Limit:** If a model misreads what someone wants, the case starts on the wrong path. Every case goes back to the records, so a wrong reading can delay a freeze but can't cause one alone.

## Many weak signs instead of one rule

**Chosen:** Each account that stolen money reached gets a score from plain signs: first payment from a stranger, far more money than in its usual month, money that leaves within the hour, a new SIM. Signs of an honest life count against it, such as earlier dealings with the payer or steady months of business. Three points or more means freeze. One or two means ask and watch.

**Why:** The City Banking Office and Byte City Bank both warn that one sign proves nothing. An officer can read every sign in the case and disagree with it.

**Rejected:** Letting a model judge the account, because nobody could check why. We do ask a decision model for its opinion, but it counts for one point at most.

**Limit:** The weights come from the banks' documents and twelve practice cases. We have no large set of past cases to tune them on.

## A note on the payment makes us ask first

**Chosen:** When a reported payment carries a note, such as "rent" or "laptop", we ask the caller how it happened before we freeze anything. A model compares the answer with the note. A story that explains the note changes nothing, and the other signs decide. One that doesn't counts four points for the account that was paid.

**Why:** A thief can write "rent" to look innocent, and a liar can forget that their own note says "laptop". Only the story tells the two apart.

**Rejected:** Ignoring notes, because we froze an innocent seller in a test. Trusting them, because we told a real victim that it wasn't a theft.

**Limit:** It costs about 5 city minutes, and the money can leave in that time. A liar with a good story can still get through, as long as the account also looks criminal.

## Officers teach us with one sign, not with an order

**Chosen:** When an officer corrects our check of an account, they say whether its owner is honest or a criminal. A later account of the same type that shares two thirds of the signs then gets one more sign: two points towards honest, or one towards criminal. The check shows which correction counted.

**Why:** The same pattern can fool us twice, and an officer knows things that no record shows. But one person can be wrong too, so a correction moves a close case and never beats strong evidence. A wrong freeze harms an innocent person, so "honest" weighs more.

**Limits we set:** Only the bank that the case or the account belongs to has a say. A correction counts in cases that begin after it, so a restart can't change a decision. When corrections disagree, none counts. The officer's own words are shown to their bank, and never read by a model. Corrections don't count when somebody asks us to release frozen money, because a thief would gain from that.

**Rejected:** Giving the officers' texts to a model as instructions, because nobody could foresee what they change. Learning new weights, because a handful of corrections is too little to learn from.

**Limit:** A mule that looks like a corrected account gains two points too. We then ask and watch instead of freezing.

## Accounts from one attack are judged together

**Chosen:** When an attack empties a wallet into three accounts in two minutes, one clear mule makes the other two more suspicious.

**Why:** Judged alone, two accounts in a practice case looked almost normal. We watched them, and 40,000 Tk was taken out as cash.

## Stolen money leaves first

**Chosen:** If an account holds its owner's money and stolen money, we assume that the stolen part moves on first. Small payments to familiar shops don't count.

**Why:** It follows how the crew works, and we never freeze more than the stolen amount that should still be there.

**Rejected:** Freezing the whole balance, which the banks forbid. Splitting every payment in proportion, which would spread tiny freezes over honest shops.

## A case is an ordinary function that can start again

**Chosen:** Every request has a name, and its result is saved under that name. After a restart the function runs again from the top, and requests that were already made return their saved result.

**What we learned:** We killed the backend while a freeze request was on its way. It then calculated the amount again, got a lower number, and froze the owner's own money on top. Now a request that was already sent always counts with its own amount, and a test checks this.

**Rejected:** Keeping the state of each case in memory, which a restart loses. A separate queue system, which is one more thing that can fail on the day.

**Limit:** One process handles all cases. That is plenty for five banks, but a second copy would need a lock on each case.

## When a bank doesn't answer

**Chosen:** "The bank is down" means nothing happened, so we send the request again. "No answer" means that it may have worked, so for a freeze we first ask the city which requests the bank received.

**Why:** Sending a freeze twice could lock an innocent person's money twice. In a practice case the lost request had in fact arrived, and we found it this way.

## The API beats the document

Neon's circular says that a temporary freeze lasts 30 minutes. In our test the city ended one after 20. So we renew after 10 minutes, and keep renewing until the police report arrives.

## Replies never leak

**Chosen:** What we tell a caller about a theft or a freeze comes from fixed texts in Bangla, Banglish and English. They never contain another person's name, balance or account.

**Rejected:** Letting a model write these replies. They would sound warmer, but one slip would break the privacy rules.

## Answers to ordinary questions come only from the bank's own texts

**Chosen:** A model first picks up to four fitting documents by title. A second call answers from those and from the notices that the bank has at that moment. It must name its sources, and officers see them in the recorded step. Code leaves out documents that aren't in force today or belong to another bank, and the fraud desk's manuals, which would teach a thief how freezes work.

**Also checked in code:** A number of three digits or more in the answer must stand in the question or in the texts that the model got. Otherwise the caller hears that we can't give a sure answer.

**Rejected:** Sending every document with every question, which costs several times more. Searching by words, because callers write Banglish and many documents are in English or Bangla.

**Limit:** A wrong small number, such as "3 days" instead of "5 days", isn't caught. Announcements that start later, such as a branch that moves next week, get no answer until their day.

## The server decides what an officer sees

**Chosen:** Every portal route checks who is asking before it answers, and takes the bank from the signed-in account, never from the request. The account is read again for each request, so approving an officer or suspending a bank works at once. A test goes through every route and checks that none answers without a sign-in, and that an officer reaches no admin route.

**Rejected:** Hiding things only in the page, because anyone can call the server directly. Keeping the role and the approval inside a signed token, because an officer of a suspended bank could go on until it expired.

**Limit:** Each request costs one more small query.

## We approve each officer, not only the bank

**Chosen:** The admin approves or declines every person who signs up. A second officer of an approved bank waits too. Declining removes the sign-up, and an approved officer can't be declined by accident.

**Rejected:** Approving a bank once. Then anyone could pick that bank in the sign-up form and read its cases.

**Limit:** We don't verify emails, so the admin must know whom they approve.

## Suspending a bank closes only its portal

**Chosen:** The portal's status is kept apart from the cases, and the decision engine never reads it. Cases of a suspended bank, or of one without any officer, are handled as usual.

**Why:** Stolen money doesn't wait for an admin's click.

## Notices are replaced, not overwritten

**Chosen:** A notice that is replaced or removed stays in the database with the time it ended. Only current notices are used.

**Why:** We can still show what an old answer was based on. Notices have their own table, apart from the rules for freezing, so a notice can't allow a freeze.

## Phone numbers are hidden where a log line is written

**Chosen:** One filter changes every finished line just before it is written, including error tracebacks and the web server's own lines. It knows +880, dashes, spaces, Bangla digits and invisible characters.

**Rejected:** Leaving numbers out in each place that logs. An error can quote a whole database row, and one forgotten place is enough to leak.

**Limit:** It hides mobile numbers, and any number that starts with the country code. A landline without the code stays visible. It covers our backend, not the database's own log.

## What each bank sees in a cross-bank case

**Chosen:** A bank sees a case when its own customer opened it (`HOME`) or when we froze an account at that bank (`FREEZE_BANK`). Each bank sees only its own freezes and never another bank's account IDs. A `FREEZE_BANK` sees the case's investigation steps and rule basis, but not the home bank's customer ID, caller reply or bank report. An unrelated bank gets 404. The server also replaces other banks' account ids inside the text of each step, and leaves out what the victim wrote and what we answered when a `FREEZE_BANK` reads it.

**Why:** A bank whose customer's account was frozen must be able to audit why we froze it and which document allowed it, without exposing the victim's identity or private messages from the originating bank. Returning 404 to unrelated banks avoids revealing whether a case exists.

**Rejected:** Hiding cross-bank cases from the receiving bank, which would leave officers with unexplained freezes. Sharing the entire case record across banks, which would leak customer IDs and replies across institutions.

## Officers can open the evidence, and we keep our own copy

**Chosen:** Each transfer, caller's answer and PDF behind a decision opens from the case page. A background task copies the transfers and PDFs of a case into our database once it is closed. Only the customer's own bank can open what the customer wrote or sent. The bank that froze the money sees the transfers, with other banks' account ids hidden.

**Why:** A reason is worth little if nobody can check what it rests on, and the city may not be there later.

**Rejected:** Copying while the case is open, because the investigation needs the city more than the copy does. Until the case is closed, a click asks the city.

**Limit:** A PDF is shown as it came. It can name an account at another bank, because the customer sent it that way.

## Linked cases and the money map

**Chosen:** Both derive from the shared `movements` table plus each account's latest `ASSESS` verdict in `steps` (and `freezes`). Two cases link only within the same run when stolen money reached a shared non-`CASH` account judged `CRIMINAL` (or frozen) and not judged `HONEST` in either case. On a cross-bank `FREEZE_BANK` view, the money map shows only hops touching that bank and masks the home bank's originating victim account; linked cases from other banks show only case ID, bank and amount (`can_open: false`). An account's id shows only to the bank that holds it. The victim's own bank sees how much was frozen at each stop.

**Why:** Keeps the rule strictly aligned with the plan (never linking through `CASH` or honest merchants/accounts), avoids cross-run collisions when `R-1` repeats, and preserves bank-to-bank privacy.

## High-contrast operations dashboard with transparent AI attribution

**Chosen:** High-contrast light cards (`#FFFFFF` on `#F5F7FB`) with near-black ink (`#0B1526`), semantic gold/blue/green/red accents, and one consistent four-state money bar (`Frozen`, `Frozen for now`, `Still moving`, `Taken as cash`) with an always-visible legend and percentage recovery badge. Every view separates runs by internal `run_key` (never by reusable `run_id`), shows per-run multi-bank API connectivity and privacy-scoped cross-bank freeze corridors, and renders each case's Decision & AI Flow with explicit actor attribution (AI extraction/advice vs. deterministic Rule Engine code vs. Bank API execution) plus an inline reader for supporting bank rules.

**Rejected:** A low-contrast dark dashboard, which washes out on a projector; heavy UI component libraries, which slow down builds; and interleaving raw AI telemetry cards on wall-clock timestamps separately from city-clock case steps, which confused officers following a case timeline.

**Limit:** Live pages poll the server every 5 seconds (15 seconds for secondary cost/officer summaries), so displayed state can lag behind live events by a few seconds.

## One server instead of a cluster

**Chosen:** One 4 GB AWS Lightsail server in Sydney (`ap-southeast-2`) running four Docker containers (`web` Caddy, `backend`, `db` Postgres, `team` read-only monitor). The backend runs as a single Uvicorn process with an in-process async worker and an `asyncpg` pool (`max_size=25`), with Caddy holding requests up to 4 seconds during a restart (`lb_try_duration 4s`).

**Why:** One process means the background worker never handles the same event twice without distributed locks, and restarting or rolling back the live version takes seconds. Every event, city-API response and case state lives in Postgres on disk, and the city keeps every event for `events_after` catch-up.

**Measured:** Withstood a 1,307-request live stress probe with zero server errors; a deliberate mid-request backend crash still answered every request; under 60 concurrent password guesses, event latency dropped from 12.8 s before rate-limiting/scrypt queuing to 4.1 s (slowest server-side event handling 0.1 s).

**Rejected:** A multi-node cluster or Kubernetes, which adds network hops, distributed locking, and extra failure modes for a five-bank workload.

**Limit:** One host is a single point of failure while the machine itself is down, though Docker restarts all containers automatically after a crash or reboot and `catch_up_all()` replays missed events.

## Model chain, scan cross-check, and cost

**Chosen:**
- **Gemini 3.5 Flash-Lite** for reading messages, PDFs, rule changes and ordinary questions.
- **Gemma 4 26B** (via Gemini API) as a second reader for numbers on scanned PDFs; any disagreement between the two models is flagged as `unreadable` instead of silently trusting a misread digit.
- **DeepSeek V4.1 Flash** on a Modal endpoint (`gh-deepseek`) as the automatic text backup when Google refuses or fails, with **Gemini Helium** as a third try.
- **Gemini Decision 2** as an advisory suspicion opinion capped at 1 point (never deciding a freeze on its own).

**Measured:**
- **50-message burst in 40 seconds:** 50/50 answered right (Google refused 24; DeepSeek answered all 24).
- **10 hard Bangla scans:** Flash-Lite read 7 amounts right and Gemma read 9; comparing the two caught all 4 mistakes.
- **Cost:** 46 LLM calls across two local runs (13 cases) totalled $0.02.

**Rejected:** **Puku** (~20× the price of Flash-Lite and 8–11 seconds per message) and a single-provider text setup (which failed almost half of a 50-message burst under safety/rate refusals).

**Limit:** Scanned PDFs currently have no non-Google fallback, and the free-tier Gemini key is rate-limited until billing is enabled in AI Studio.

## One-time code (OTP) verification

**Chosen:** Verify caller ownership against the bank's own customer and account records from the city API rather than sending a one-time code, and require documentary proof (receipts/GD) whenever records alone do not establish the theft.

**Why:** In the bank-rule and test scenarios, the caller's phone/customer record from the city API already establishes which accounts belong to the caller; adding an extra OTP round-trip on every report costs city minutes during which stolen funds can be cashed out.

**Rejected:** Gating every cross-account report behind an OTP round-trip before starting investigation.

**Limit:** If a caller legitimately reports on behalf of a third party's account without matching customer records, we cannot verify third-party consent via OTP and instead treat the claim cautiously without leaking account details.

## Validation error hygiene, sign-in throttling, and database logs

**Chosen:** A custom FastAPI `RequestValidationError` handler strips `input` and `ctx` from all 422 responses so submitted passwords, keys or payloads are never echoed back. `/api/sign-in` uses a two-tier rate limiter: per-email (`10` failed tries/min), per-IP (`15` failed tries/30s), and global (`30` failed tries/30s), with valid logins refunded. Once an IP or the server enters spray state, nonexistent emails receive instant `429` before `scrypt` while existing accounts with fewer than 5 recent failures can still sign in cleanly—blocking brute-force and password spraying without collateral lockouts on shared venue NAT Wi-Fi—alongside a bounded single-slot `scrypt` thread queue (`MOST_WAITING = 10`). Postgres runs with `-c log_error_verbosity=terse` so database error logs do not print caller message payloads.

**Why:** Our own live security probe found that default Pydantic 422 errors echoed oversized passwords verbatim and that rotating proxy IPs could bypass IP-only sign-in throttling.
