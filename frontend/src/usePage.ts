import { useSyncExternalStore } from "react";

/** The page is in the address, such as #/cases/5, so the back button and a refresh both work. */
export function usePage(): string[] {
  const hash = useSyncExternalStore(listen, () => location.hash);
  return hash.replace(/^#\//, "").split("/").filter(Boolean);
}

function listen(onChange: () => void) {
  addEventListener("hashchange", onChange);
  return () => removeEventListener("hashchange", onChange);
}
