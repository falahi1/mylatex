import { expect, test } from "vitest";
import pdfMain from "pdfjs-dist/build/pdf.mjs?raw";
import pdfWorker from "pdfjs-dist/build/pdf.worker.min.mjs?raw";

// The CSP has no 'unsafe-eval'. pdf.js 6 dropped its eval paths and the isEvalSupported option with them;
// this fails if an upgrade brings code generation back, so the option (or the CSP) can be looked at again.
test("pdf.js as bundled never generates code (the CSP has no unsafe-eval)", () => {
  for (const src of [pdfMain, pdfWorker]) {
    expect(src.length).toBeGreaterThan(100_000);
    expect(src).not.toMatch(/new Function\(|[^\w$.]eval\(/);
    expect(src).not.toMatch(/isEvalSupported/);
  }
});
