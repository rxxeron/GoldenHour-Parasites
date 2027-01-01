import { type SyntheticEvent, useState } from "react";
import { ApiError, del, type Notice, post, put } from "../api";
import { ListNote } from "../ListNote";
import { useLoaded } from "../useLoaded";
import { clock, day } from "../words";

export function Notices() {
  const notices = useLoaded<Notice[]>("/notices");
  const [replacing, setReplacing] = useState<Notice>();
  const [problem, setProblem] = useState<string>();

  async function remove(notice: Notice) {
    setProblem(undefined);
    try {
      await del(`/notices/${notice.notice_key}`);
      if (replacing === notice) setReplacing(undefined);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    }
    await notices.reload();
  }

  return (
    <>
      <header className="stack tight">
        <h1>Notices</h1>
        <p className="soft">We use these to answer your customers' questions. They never allow a freeze.</p>
      </header>
      <div className="columns">
        <section className="card stack tight">
          <h2>In use now</h2>
          {problem && (
            <p className="problem" role="alert">
              {problem}
            </p>
          )}
          <ListNote list={notices} empty="Your bank has no notices now." />
          <ul className="rows">
            {notices.data?.map((notice) => (
              <li key={notice.notice_key} className="line">
                <div className="grow">
                  <h3>{notice.title}</h3>
                  <p>{notice.body}</p>
                  <small>
                    Added {day(notice.written_at)} at {clock(notice.written_at)}
                  </small>
                </div>
                <button aria-label={`Replace ${notice.title}`} onClick={() => setReplacing(notice)}>
                  Replace
                </button>
                <button className="danger" aria-label={`Remove ${notice.title}`} onClick={() => remove(notice)}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
        </section>
        <NoticeForm
          key={replacing?.notice_key}
          replacing={replacing}
          onSaved={notices.reload}
          onDone={() => setReplacing(undefined)}
        />
      </div>
    </>
  );
}

interface NoticeFormProps {
  replacing?: Notice;
  onSaved: () => Promise<void>;
  onDone: () => void;
}

function NoticeForm({ replacing, onSaved, onDone }: NoticeFormProps) {
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function save(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const notice = Object.fromEntries(new FormData(form));
    setBusy(true);
    setProblem(undefined);
    try {
      await (replacing ? put(`/notices/${replacing.notice_key}`, notice) : post("/notices", notice));
      form.reset();
      await onSaved();
      onDone();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="panel" onSubmit={save}>
      <h2>{replacing ? "Replace this notice" : "Add a notice"}</h2>
      <label>
        Title
        <input name="title" required maxLength={200} defaultValue={replacing?.title} />
      </label>
      <label>
        What should customers know?
        <textarea name="body" rows={4} required maxLength={4000} defaultValue={replacing?.body} />
      </label>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      <button className="primary" disabled={busy}>
        {replacing ? "Replace notice" : "Add notice"}
      </button>
      {replacing && (
        <button type="button" onClick={onDone}>
          Cancel
        </button>
      )}
      <p className="soft">The next answer uses it at once.</p>
    </form>
  );
}
