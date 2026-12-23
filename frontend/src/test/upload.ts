import { act } from "@testing-library/react";
import { vi } from "vitest";

/** An XMLHttpRequest that waits for the test: it reports progress, answers or fails when told to. */
export class MockUpload {
  static all: MockUpload[] = [];
  method = "";
  url = "";
  body: unknown;
  status = 0;
  statusText = "";
  responseText = "";
  aborted = false;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;

  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  send(body: unknown) {
    this.body = body;
    MockUpload.all.push(this);
  }
  abort() {
    this.aborted = true;
    this.onabort?.();
  }

  get params() {
    return new URL(this.url, "http://localhost").searchParams;
  }
  progress(loaded: number, total: number) {
    act(() => this.upload.onprogress?.({ lengthComputable: true, loaded, total }));
  }
  async answer(status: number, body: unknown) {
    this.status = status;
    this.responseText = JSON.stringify(body);
    await act(async () => this.onload?.());
  }
  async fail() {
    await act(async () => this.onerror?.());
  }
}

/** Stubs XMLHttpRequest; the sent requests are in `MockUpload.all`. */
export function mockUploads() {
  MockUpload.all = [];
  vi.stubGlobal("XMLHttpRequest", MockUpload);
  return MockUpload.all;
}
