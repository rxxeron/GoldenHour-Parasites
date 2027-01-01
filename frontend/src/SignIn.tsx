import { type SyntheticEvent, useEffect, useState } from "react";
import { ApiError, post } from "./api";
import { useLoaded } from "./useLoaded";
import { usePage } from "./usePage";

export function SignIn({ onSignedIn }: { onSignedIn: () => Promise<void> }) {
  const [page = ""] = usePage();
  const isNew = page === "sign-up";
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();

  // Clear typed password and errors whenever the user switches between sign-in and sign-up (including Back/Forward).
  useEffect(() => {
    setPassword("");
    setProblem(undefined);
  }, [isNew]);

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    const submittedPassword = password;
    setBusy(true);
    setProblem(undefined);
    try {
      if (isNew) {
        await post("/sign-up", { email: form.email, password: submittedPassword, bank: form.bank });
        window.location.hash = "#/sign-in";
      }
      await post("/sign-in", { email: form.email, password: submittedPassword });
      setPassword("");
      await onSignedIn();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    } finally {
      setBusy(false);
    }
  }

  function switchForm() {
    setPassword("");
    setProblem(undefined);
    window.location.hash = isNew ? "#/sign-in" : "#/sign-up";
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
            value={password}
            onChange={(event) => setPassword(event.target.value)}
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
