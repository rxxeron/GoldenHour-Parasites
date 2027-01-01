import { AdminPanel } from "./AdminPanel";
import { type Me, post } from "./api";
import { BankPortal } from "./BankPortal";
import { SignIn } from "./SignIn";
import { useLoaded } from "./useLoaded";

export function App() {
  const { data: me, error, reload } = useLoaded<Me>("/me");

  if (error?.status === 401) return <SignIn onSignedIn={reload} />;
  if (error) return <Message title="Something went wrong" text={error.message} onCheckAgain={reload} />;
  if (!me) return null;

  async function signOut() {
    await post("/sign-out").finally(reload);
  }

  return (
    <>
      <header className="top-bar">
        <strong>Golden Hour</strong>
        <span>{me.bank_name ?? "Admin panel"}</span>
        <span className="email">{me.email}</span>
        <button onClick={signOut}>Sign out</button>
      </header>
      <Home me={me} onCheckAgain={reload} />
    </>
  );
}

/** What this person may open. The server checks the same for every request. */
function Home({ me, onCheckAgain }: { me: Me; onCheckAgain: () => void }) {
  if (me.role === "ADMIN") return <AdminPanel />;
  if (me.suspended) {
    return (
      <Message
        title="Your bank's portal is suspended"
        text="An admin closed it for now. We still handle your bank's cases in the meantime."
        onCheckAgain={onCheckAgain}
      />
    );
  }
  if (!me.approved) {
    return (
      <Message
        title="Waiting for approval"
        text={`An admin must approve your account before you can see anything from ${me.bank_name}.`}
        onCheckAgain={onCheckAgain}
      />
    );
  }
  return <BankPortal />;
}

interface MessageProps {
  title: string;
  text: string;
  onCheckAgain: () => void;
}

function Message({ title, text, onCheckAgain }: MessageProps) {
  return (
    <main className="narrow">
      <section className="card">
        <h1>{title}</h1>
        <p>{text}</p>
        <button onClick={onCheckAgain}>Check again</button>
      </section>
    </main>
  );
}
