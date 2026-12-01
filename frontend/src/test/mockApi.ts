import { vi } from "vitest";

type Handler = (body: unknown) => unknown;

/**
 * Stubs fetch. Keys are "METHOD /path?query" relative to /api/v1; a missing route answers 404.
 * A handler may return a Response to answer with a status of its own.
 */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: { key: string; body: unknown }[] = [];
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api\/v1/, "")}`;
    // A raw upload body (Blob) is passed through as it is.
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ key, body });
    if (!(key in routes)) {
      return new Response(JSON.stringify({ code: "not_found", message: "no route " + key }), { status: 404 });
    }
    const r = routes[key];
    const out = typeof r === "function" ? await (r as Handler)(body) : r;
    if (out instanceof Response) return out;
    return out === undefined ? new Response(null, { status: 204 }) : new Response(JSON.stringify(out), { status: 200 });
  });
  vi.stubGlobal("fetch", fn);
  return { calls, fn, keys: () => calls.map((c) => c.key) };
}
