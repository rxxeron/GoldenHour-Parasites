import { useCallback, useEffect, useState } from "react";
import { ApiError, get } from "./api";

/** Without `data` or an `error`, it is still loading. */
export interface Loaded<T> {
  data?: T;
  error?: ApiError;
  reload: () => Promise<void>;
}

/** Data from the backend, with what went wrong and a way to load it again. */
export function useLoaded<T>(path: string): Loaded<T> {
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
  }, [reload]);

  return { data, error, reload };
}
