import type { Notice } from "./api";
import { ListNote } from "./ListNote";
import { useLoaded } from "./useLoaded";

export function BankPortal() {
  const notices = useLoaded<Notice[]>("/notices");
  return (
    <main>
      <section className="card">
        <h1>Notices</h1>
        <p>We use these to answer your customers' questions. They never allow a freeze.</p>
        <ListNote list={notices} empty="Your bank has no notices now." />
        <ul className="rows">
          {notices.data?.map((notice) => (
            <li key={notice.notice_key}>
              <div className="grow">
                <strong>{notice.title}</strong>
                <p>{notice.body}</p>
              </div>
              <time dateTime={notice.written_at}>{new Date(notice.written_at).toLocaleString()}</time>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
