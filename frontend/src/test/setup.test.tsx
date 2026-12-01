import { useEffect } from "react";
import { afterAll, afterEach, expect, test, vi } from "vitest";
import { render } from "@testing-library/react";

/** What a component's unmount-time request saw as `fetch`. */
const seen: unknown[] = [];
const stub = vi.fn(async () => new Response(null, { status: 204 }));

function Leaver() {
  useEffect(() => () => void seen.push(globalThis.fetch), []);
  return null;
}

// The ordering many test files use: their own afterEach unstubs. The global hook in setup.ts must still unmount first.
afterEach(() => {
  vi.unstubAllGlobals();
});
afterAll(() => {
  expect(seen).toEqual([stub]);
});

test("components unmount before globals are restored, whatever a file's own afterEach does", () => {
  vi.stubGlobal("fetch", stub);
  render(<Leaver />);
});
