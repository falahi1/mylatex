import { afterEach, expect, test, vi } from "vitest";
import { ApiError, api } from "./client";
import { useConnection } from "../stores/connection";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("client: error body maps to ApiError code/message/detail", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ code: "not_found", message: "No such file", detail: { path: "a.tex" } }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      }),
    ),
  );
  const err = await api.get("/files/a.tex").catch((e) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect(err).toMatchObject({ status: 404, code: "not_found", message: "No such file", detail: { path: "a.tex" } });
});

test("client: sends JSON bodies to /api/v1 and returns parsed JSON; 204 gives undefined", async () => {
  const f = vi
    .fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: 1 }), { status: 200 }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", f);
  expect(await api.patch("/settings", { "ui.scale": 110 })).toEqual({ ok: 1 });
  expect(await api.del("/x")).toBeUndefined();
  const [url, init] = f.mock.calls[0];
  expect(url).toBe("/api/v1/settings");
  expect(init.method).toBe("PATCH");
  expect(init.body).toBe(JSON.stringify({ "ui.scale": 110 }));
  expect(init.headers["Content-Type"]).toBe("application/json");
  expect(f.mock.calls[1][1].method).toBe("DELETE");
});

test("client: network failure reports to connection", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
  const spy = vi.spyOn(useConnection.getState(), "reportFailure").mockImplementation(() => {});
  const err = await api.get("/x").catch((e) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect(err).toMatchObject({ status: 0, code: "network" });
  expect(spy).toHaveBeenCalled();
});
