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
| `src/App.tsx` | Decides what a person sees |
| `src/SignIn.tsx` | Sign in, and sign up for a bank |
| `src/AdminPanel.tsx` | Approve officers, suspend and restore banks |
| `src/BankPortal.tsx` | What an approved officer sees |
| `src/api.ts` | Requests to the backend, and the shape of its answers |

The page only hides what a person can't use. The server makes the real check, in `backend/app/portal/access.py`.
