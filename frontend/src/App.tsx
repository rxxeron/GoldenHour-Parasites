import { Component, type ReactNode } from "react";
import { Activity } from "./admin/Activity";
import { Banks } from "./admin/Banks";
import { CostsPage } from "./admin/CostsPage";
import { type Me, post } from "./api";
import { CasePage } from "./bank/CasePage";
import { Cases } from "./bank/Cases";
import { Corrections } from "./bank/Corrections";
import { Documents } from "./bank/Documents";
import { Freezes } from "./bank/Freezes";
import { LinkedCases } from "./bank/LinkedCases";
import { Notices } from "./bank/Notices";
import { SignIn } from "./SignIn";
import { useLoaded } from "./useLoaded";
import { usePage } from "./usePage";
import { BankNames } from "./words";

const BANK_PAGES = { cases: Cases, freezes: Freezes, linked: LinkedCases, corrections: Corrections, notices: Notices, documents: Documents };
const AdminDocuments = () => <Documents path="/admin/documents" />;
const ADMIN_PAGES = { activity: Activity, banks: Banks, costs: CostsPage, documents: AdminDocuments };

export function App() {
  const { data: me, error, reload } = useLoaded<Me>("/me");
  const { data: names = {} } = useLoaded<Record<string, string>>("/banks");
  const [page = "", item] = usePage();

  if (error?.status === 401) return <SignIn onSignedIn={reload} />;
  if (error) {
    return (
      <main>
        <Message look="red" title="Something went wrong" text={error.message} onCheckAgain={reload} />
      </main>
    );
  }
  if (!me) {
    return (
      <div className="boot-shell" role="status" aria-live="polite">
        <div className="boot-card">
          <div className="boot-mark" aria-hidden="true">
            GH
          </div>
          <div>
            <strong>Golden Hour</strong>
            <div className="soft">Checking session…</div>
          </div>
        </div>
      </div>
    );
  }

  async function signOut() {
    try {
      await post("/sign-out");
    } catch {
      // Reload /me either way so the UI reflects the real session state
    } finally {
      await reload();
    }
  }

  // The server checks the same for every request. This only decides what to show.
  const isOpen = me.role === "ADMIN" || (me.approved && !me.suspended);
  const pages: Record<string, () => React.ReactNode> = me.role === "ADMIN" ? ADMIN_PAGES : BANK_PAGES;
  const current = page in pages ? page : me.role === "ADMIN" ? "activity" : "cases";
  const Page = pages[current] ?? Cases;

  return (
    <BankNames value={names}>
      <header className="top-bar">
        <a className="wordmark" href={me.role === "ADMIN" ? "#/activity" : "#/cases"}>
          <svg width="24" height="24" viewBox="0 0 32 32" aria-hidden="true">
            <circle cx="16" cy="16" r="13.5" fill="none" stroke="currentColor" strokeWidth="3" />
            <path d="M16 8v8.5l5.5 3.5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
          </svg>
          <span>Golden Hour</span>
        </a>
        {isOpen && (
          <nav aria-label="Pages">
            {Object.keys(pages).map((name) => (
              <a key={name} href={`#/${name}`} aria-current={name === current ? "page" : undefined}>
                {name.charAt(0).toUpperCase() + name.slice(1)}
              </a>
            ))}
          </nav>
        )}
        <div className="account">
          <span className="account-badge" title={me.email}>
            {me.bank_name ?? "Admin"}
          </span>
          <button className="compact" onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>
      <main>
        <ErrorBoundary>
          {!isOpen ? (
            <Closed me={me} onCheckAgain={reload} />
          ) : current === "cases" && item && /^\d+$/.test(item) ? (
            <CasePage key={item} caseKey={item} />
          ) : (
            <Page />
          )}
        </ErrorBoundary>
      </main>
    </BankNames>
  );
}

function Closed({ me, onCheckAgain }: { me: Me; onCheckAgain: () => void }) {
  return me.suspended ? (
    <Message
      look="red"
      title="Your bank's portal is suspended"
      text="An admin closed it for now. We still handle your bank's cases in the meantime."
      onCheckAgain={onCheckAgain}
    />
  ) : (
    <Message
      look="gold"
      title="Waiting for approval"
      text={`An admin must approve your account before you can see anything from ${me.bank_name}.`}
      onCheckAgain={onCheckAgain}
    />
  );
}

interface MessageProps {
  look: "red" | "gold";
  title: string;
  text: string;
  onCheckAgain: () => void;
}

function Message({ look, title, text, onCheckAgain }: MessageProps) {
  return (
    <section className={`panel message ${look}`}>
      <h1 className="number">{title}</h1>
      <p>{text}</p>
      <button className="primary" onClick={onCheckAgain}>
        Check again
      </button>
    </section>
  );
}

class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <Message
          look="red"
          title="Something went wrong"
          text="This view hit an unexpected error."
          onCheckAgain={() => {
            this.setState({ failed: false });
            window.location.reload();
          }}
        />
      );
    }
    return this.props.children;
  }
}
