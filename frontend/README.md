# Front end

The admin panel and the bank portal, in React and TypeScript.

## Run it

You need Node and the [backend](../backend/README.md) on port 9000. In this folder:

```
npm install
npm run dev
```

Open http://localhost:5173. Sign in with the `ADMIN_EMAIL` and `ADMIN_PASSWORD` from the backend's `.env`, or sign up as an officer.

Check the types with `npm run check`. Build with `npm run build`.

## Where things are

| Path | What it does |
|---|---|
| `src/App.tsx` | The top bar, and which page a person sees |
| `src/SignIn.tsx` | Sign in, and sign up for a bank |
| `src/bank` | The bank portal: cases, one case, freezes, linked cases, corrections, notices and documents |
| `src/admin` | The admin panel: activity and failures, banks and officers, LLM costs |
| `src/MoneyBar.tsx` | How much stolen money is frozen, in one bar |
| `src/MoneyMap.tsx` | Where the stolen money of a case went |
| `src/words.ts` | Turns amounts, times and codes into words |
| `src/api.ts` | Requests to the backend, and the shape of its answers |

The page only hides what a person can't use. The server makes the real check, in `backend/app/portal/access.py`.

## Optional tasks and how to check them

- **Linked cases:** Sign in as an approved bank officer and open **Linked** in the top bar (or open any case and check the **Linked cases** panel on the right). Cases in the same run that sent stolen money to a shared criminal account are grouped together; `CASH` and accounts judged honest are never used to link cases.
- **Money map:** Open any theft case in the bank portal to view the **Where the money went** flow diagram showing how stolen funds moved across accounts and banks, with other banks' account IDs hidden.
- **Officer corrections:** On any case page, record a correction on a step under **What we did, step by step**, then open **Corrections** in the top bar to see all corrections recorded by your bank.
