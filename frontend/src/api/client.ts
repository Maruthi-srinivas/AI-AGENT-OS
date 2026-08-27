import { clearSession, getAccessToken, setSession } from "../auth/session";

export class AuthError extends Error {
  constructor() {
    super("unauthorized");
    this.name = "AuthError";
  }
}

const API = "/api/v1";

export function errorMessage(body: unknown, fallback = "Request failed"): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  }
  return fallback;
}

let refreshInFlight: Promise<boolean> | null = null;

export async function refreshAccess(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    const res = await fetch(`${API}/auth/refresh`, {
      method: "POST",
      credentials: "include",
      signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) return false;
    const body = (await res.json()) as { access_token?: string };
    if (!body.access_token) return false;
    setSession(body.access_token);
    return true;
  })();
  try {
    return await refreshInFlight;
  } finally {
    refreshInFlight = null;
  }
}

type ApiOptions = RequestInit & {
  json?: unknown;
  retry?: boolean;
};

export async function api(path: string, opts: ApiOptions = {}): Promise<Response> {
  const headers = new Headers(opts.headers);
  const token = getAccessToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = opts.body;
  if (opts.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(opts.json);
  }
  const retry = opts.retry;
  const init: RequestInit = { method: opts.method, headers, credentials: "include", body, signal: opts.signal };
  const res = await fetch(`${API}${path}`, init);
  if (res.status === 401 && retry !== false) {
    const ok = await refreshAccess();
    if (ok) return api(path, { ...opts, retry: false });
    clearSession();
    throw new AuthError();
  }
  return res;
}

export type SseEvent = { event: string; data: Record<string, unknown> };

export async function readSse(
  path: string,
  onEvent: (event: SseEvent) => void | boolean | Promise<void | boolean>,
): Promise<void> {
  const res = await api(path);
  if (!res.ok || !res.body) throw new Error("SSE failed");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const block of parts) {
      let event = "message";
      let raw = "{}";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        if (line.startsWith("data:")) raw = line.slice(5).trim();
      }
      let data: Record<string, unknown> = {};
      try {
        data = JSON.parse(raw || "{}") as Record<string, unknown>;
      } catch {
        data = { text: raw };
      }
      const stop = await onEvent({ event, data });
      if (stop) return;
    }
  }
}
