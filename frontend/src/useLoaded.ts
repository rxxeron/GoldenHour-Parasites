import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get } from "./api";

/** Without `data` or an `error`, it is still loading. */
export interface Loaded<T> {
  data?: T;
  error?: ApiError;
  updatedAt?: Date;
  reload: () => Promise<void>;
}

/** How often pages that show live work load it again. */
export const LIVE = 5_000;

/** Slower cadence for secondary summary tables (costs, officers). */
export const SLOW = 15_000;

/** Data from the backend, with what went wrong and a way to load it again. `every` loads it again by itself. */
export function useLoaded<T>(path: string, every?: number): Loaded<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError>();
  const [updatedAt, setUpdatedAt] = useState<Date>();
  const requestId = useRef(0);

  const reload = useCallback(async () => {
    const id = ++requestId.current;
    try {
      const next = await get<T>(path);
      if (id !== requestId.current) return;
      setData(next);
      setError(undefined);
      setUpdatedAt(new Date());
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      if (id !== requestId.current) return;
      setError(problem);
    }
  }, [path]);

  useEffect(() => {
    setData(undefined);
    setError(undefined);
    setUpdatedAt(undefined);
    let stopped = false;
    let timer: number | undefined;

    async function poll() {
      let terminal = false;
      const id = ++requestId.current;
      try {
        const next = await get<T>(path);
        if (!stopped && id === requestId.current) {
          setData(next);
          setError(undefined);
          setUpdatedAt(new Date());
        }
      } catch (problem) {
        if (!(problem instanceof ApiError)) throw problem;
        terminal = problem.status === 401 || problem.status === 403 || problem.status === 404;
        if (!stopped && id === requestId.current) {
          setError(problem);
        }
      }
      if (!stopped && every && !terminal) {
        timer = window.setTimeout(() => {
          if (!stopped && !document.hidden) void poll();
          else if (!stopped) timer = window.setTimeout(() => void poll(), every);
        }, every);
      }
    }

    void poll();
    return () => {
      stopped = true;
      requestId.current += 1;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [path, every]);

  return { data, error, updatedAt, reload };
}
