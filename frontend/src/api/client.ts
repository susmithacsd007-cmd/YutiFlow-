const value = (import.meta as ImportMeta & { env: Record<string, string | undefined> }).env;
const mode = value.VITE_DATA_MODE ?? "mock";
if (mode !== "mock" && mode !== "live") throw new Error("VITE_DATA_MODE must be mock or live.");

export const isLive = mode === "live";
export const isPostgres = isLive && value.VITE_BACKEND !== "sqlite";
const base = (value.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const tokenKey = "yuktiflow.live.token";

export const liveSession = {
  get: () => sessionStorage.getItem(tokenKey),
  set: (token: string) => sessionStorage.setItem(tokenKey, token),
  clear: () => sessionStorage.removeItem(tokenKey),
};

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function request<T>(path: string, input?: unknown, key?: string, method?: "GET" | "POST" | "PUT", timeout = 12000): Promise<T> {
  if (!base) throw new Error("Set VITE_API_BASE_URL to the FastAPI /api/v1 address.");
  const token = liveSession.get();
  const headers = new Headers();
  if (input !== undefined) headers.set("Content-Type", "application/json");
  if (key) headers.set("Idempotency-Key", key);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try {
    response = await fetch(base + path, { method: method ?? (input === undefined ? "GET" : "POST"), headers,
      body: input === undefined ? undefined : JSON.stringify(input), signal: AbortSignal.timeout(timeout) });
  } catch {
    throw new Error("Could not reach FastAPI. Check that the backend is running and retry.");
  }
  if (!response.ok) {
    if (response.status === 401 && path !== "/auth/login") {
      liveSession.clear();
      window.dispatchEvent(new Event("yukti-session-expired"));
    }
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message = Array.isArray(detail)
      ? detail.map((entry: { loc?: string[]; msg: string }) => `${entry.loc?.slice(1).join(".") ?? "Input"}: ${entry.msg}`).join(" ")
      : detail?.message;
    throw new ApiError(response.status, typeof message === "string"
      ? message.replace(/\bdemo\b/gi, (word) => word === "DEMO" ? "SAMPLE" : "sample")
      : `FastAPI request failed (${response.status}).`);
  }
  return response.json();
}

/** Keep the same key after a failed or timed-out request with identical input. */
export function retryKey() {
  let last = "";
  let key = "";
  return (payload: unknown) => {
    const serialized = JSON.stringify(payload);
    if (serialized !== last) {
      last = serialized;
      key = crypto.randomUUID();
    }
    return key;
  };
}
