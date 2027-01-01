import { useCallback, useEffect, useState } from "react";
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

  const reload = useCallback(async () => {
    try {
      setData(await get<T>(path));
      setError(undefined);
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setError(problem);
    }
  }, [path]);

  useEffect(() => {
    void reload();
    if (!every) return;
    const timer = setInterval(() => void reload(), every);
    return () => clearInterval(timer);
  }, [reload, every]);

  return { data, error, reload };
}
