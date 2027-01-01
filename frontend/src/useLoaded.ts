import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get } from "./api";

/** Without `data` or an `error`, it is still loading. */
export interface Loaded<T> {
  data?: T;
  error?: ApiError;
  reload: () => Promise<void>;
}

/** How often pages that show live work load it again. */
export const LIVE = 5_000;

/** Data from the backend, with what went wrong and a way to load it again. `every` loads it again by itself. */
export function useLoaded<T>(path: string, every?: number): Loaded<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError>();
  const requestId = useRef(0);

  const reload = useCallback(async () => {
    const id = ++requestId.current;
    try {
      const next = await get<T>(path);
      if (id !== requestId.current) return;
      setData(next);
      setError(undefined);
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      if (id !== requestId.current) return;
      setError(problem);
    }
  }, [path]);

  useEffect(() => {
    setData(undefined);
    setError(undefined);
    void reload();
    const timer = every ? setInterval(() => void reload(), every) : undefined;
    return () => {
      requestId.current += 1;
      if (timer !== undefined) clearInterval(timer);
    };
  }, [reload, every]);

  return { data, error, reload };
}
