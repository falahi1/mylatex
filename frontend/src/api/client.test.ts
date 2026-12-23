import { afterEach, expect, test, vi } from "vitest";
import { ApiError, api } from "./client";
import { useConnection } from "../stores/connection";
import { mockUploads } from "../test/upload";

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

const zip = () => new File(["PK"], "a.zip");

test("client: postFile sends the raw file, reports the upload and maps answers as the other requests do", async () => {
  const sent = mockUploads();
  const onSent = vi.fn();
  const file = zip();
  const good = api.postFile("/import?x=1", file, undefined, onSent);
  expect(sent[0]).toMatchObject({ method: "POST", url: "/api/v1/import?x=1" });
  expect(sent[0].body).toBe(file);
  sent[0].progress(1, 2);
  expect(onSent).toHaveBeenCalledWith(1, 2);
  await sent[0].answer(201, { ok: 1 });
  expect(await good).toEqual({ ok: 1 });

  const bad = api.postFile("/import", file).catch((e) => e);
  await sent[1].answer(409, { code: "import_busy", message: "Busy", detail: null });
  expect(await bad).toBeInstanceOf(ApiError);
  expect(await bad).toMatchObject({ status: 409, code: "import_busy", message: "Busy" });
});

test("client: aborting postFile stops the request and is no connection failure", async () => {
  const sent = mockUploads();
  const spy = vi.spyOn(useConnection.getState(), "reportFailure").mockImplementation(() => {});
  const stop = new AbortController();
  const err = api.postFile("/import", zip(), stop.signal).catch((e) => e);
  stop.abort();
  expect(sent[0].aborted).toBe(true);
  expect(await err).toMatchObject({ status: 0, code: "aborted" });
  expect(await api.postFile("/import", zip(), stop.signal).catch((e) => e)).toMatchObject({ code: "aborted" });
  expect(sent).toHaveLength(1);
  expect(spy).not.toHaveBeenCalled();
});

test("client: a failed postFile tells a file that can't be read from a lost connection", async () => {
  const sent = mockUploads();
  const spy = vi.spyOn(useConnection.getState(), "reportFailure").mockImplementation(() => {});
  const gone = zip();
  gone.slice = () => ({ arrayBuffer: () => Promise.reject(new DOMException("gone", "NotReadableError")) }) as unknown as Blob;
  const unreadable = api.postFile("/import", gone).catch((e) => e);
  await sent[0].fail();
  expect(await unreadable).toMatchObject({ status: 0, code: "file_unreadable" });
  expect(spy).not.toHaveBeenCalled();

  const lost = api.postFile("/import", zip()).catch((e) => e);
  await sent[1].fail();
  expect(await lost).toMatchObject({ status: 0, code: "network" });
  expect(spy).toHaveBeenCalledTimes(1);
});
