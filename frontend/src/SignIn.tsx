import { type SyntheticEvent, useState } from "react";
import { ApiError, post } from "./api";
import { useLoaded } from "./useLoaded";

export function SignIn({ onSignedIn }: { onSignedIn: () => Promise<void> }) {
  const [isNew, setIsNew] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const { email, password, bank } = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setProblem(undefined);
    try {
      if (isNew) {
        await post("/sign-up", { email, password, bank });
        setIsNew(false);
      }
      await post("/sign-in", { email, password });
      await onSignedIn();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    } finally {
      setBusy(false);
    }
  }

  function switchForm() {
    setIsNew(!isNew);
    setProblem(undefined);
  }

  return (
    <main className="entry">
      <section className="promise">
        <strong>Golden Hour</strong>
        <p>We freeze stolen money before it turns into cash.</p>
      </section>
      <form onSubmit={submit}>
        <h1>{isNew ? "Sign up for a bank" : "Sign in"}</h1>
        {isNew && <p className="soft">For a bank's fraud officers. An admin checks every request.</p>}
        {isNew && <BankChoice />}
        <label>
          Email
          <input name="email" type="email" autoComplete="username" required maxLength={200} />
        </label>
        <label>
          {isNew ? "Password, at least 10 characters" : "Password"}
          <input
            name="password"
            type="password"
            autoComplete={isNew ? "new-password" : "current-password"}
            required
            minLength={isNew ? 10 : undefined}
            maxLength={200}
          />
        </label>
        {problem && (
          <p className="problem" role="alert">
            {problem}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {isNew ? "Sign up" : "Sign in"}
        </button>
        <button type="button" className="link" onClick={switchForm}>
          {isNew ? "I already have an account" : "Sign up for a bank"}
        </button>
      </form>
    </main>
  );
}

function BankChoice() {
  const { data: names = {}, error } = useLoaded<Record<string, string>>("/banks");
  return (
    <label>
      Bank
      <select name="bank" required defaultValue="">
        <option value="" disabled>
          {error ? error.message : "Choose your bank"}
        </option>
        {Object.entries(names).map(([bank, name]) => (
          <option key={bank} value={bank}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}
