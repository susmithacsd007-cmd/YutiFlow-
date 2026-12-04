import { useEffect, useState } from "react";

export function useQuery<T>(load: () => Promise<T>, keepData = false) {
  const [state, setState] = useState<{ data?: T; error?: string }>({});

  useEffect(() => {
    let active = true;
    setState((previous) => keepData ? { data: previous.data } : {});
    load().then(
      (data) => { if (active) setState({ data }); },
      (error: unknown) => {
        if (active) setState({ error: error instanceof Error ? error.message : "Could not load data." });
      },
    );
    return () => { active = false; };
  }, [load, keepData]);

  return state;
}
