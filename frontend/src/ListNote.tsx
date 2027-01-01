import type { Loaded } from "./useLoaded";

/** Says why a list shows nothing: it is loading, it failed, or it is empty. */
export function ListNote({ list, empty }: { list: Loaded<unknown[]>; empty: string }) {
  if (list.error) {
    return (
      <p className="problem" role="alert">
        {list.error.message}
      </p>
    );
  }
  if (!list.data) return <p>Loading…</p>;
  return list.data.length === 0 ? <p>{empty}</p> : null;
}
