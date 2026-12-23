import { useConnection } from "../stores/connection";

const BASE = "/api/v1";

export class ApiError extends Error {
  status: number;
  code: string;
  detail: unknown;
  constructor(status: number, code: string, message: string, detail: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

async function request<T>(method: string, path: string, body?: unknown, keepalive = false, asText = false): Promise<T> {
  const headers: Record<string, string> = {};
  const init: RequestInit = { method, headers };
  if (keepalive) init.keepalive = true; // outlives a closing page
  if (body instanceof Blob) {
    init.body = body; // a raw file body; the browser sets no JSON type
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(BASE + path, init);
  } catch {
    useConnection.getState().reportFailure();
    throw new ApiError(0, "network", "Could not reach the app");
  }
  return answer<T>(res, asText);
}

async function answer<T>(res: Response, asText = false): Promise<T> {
  if (!res.ok) {
    let data: { code?: string; message?: string; detail?: unknown } = {};
    try {
      data = await res.json();
    } catch {
      // not a JSON error body
    }
    throw new ApiError(res.status, data.code ?? "http_error", data.message ?? res.statusText, data.detail ?? null);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (asText) return text as T;
  return (text ? JSON.parse(text) : undefined) as T;
}

/**
 * POST with the file as the body, through XMLHttpRequest: fetch doesn't tell how much has been sent. Aborting `signal`
 * rejects with the code "aborted"; a file that has gone or changed since it was chosen, with "file_unreadable".
 */
function postFile<T>(path: string, file: Blob, signal?: AbortSignal, onSent?: (sent: number, total: number) => void): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const aborted = () => reject(new ApiError(0, "aborted", "The request was cancelled"));
    if (signal?.aborted) return aborted();
    const xhr = new XMLHttpRequest();
    xhr.open("POST", BASE + path);
    xhr.upload.onprogress = (e) => onSent?.(e.loaded, e.total);
    xhr.onload = () =>
      resolve(answer<T>(new Response(xhr.status === 204 ? null : xhr.responseText, { status: xhr.status, statusText: xhr.statusText })));
    xhr.onabort = aborted;
    xhr.onerror = () => {
      // The browser gives no reason, so see whether the file can still be read.
      file.slice(0, 1).arrayBuffer().then(
        () => {
          useConnection.getState().reportFailure();
          reject(new ApiError(0, "network", "Could not reach the app"));
        },
        () => reject(new ApiError(0, "file_unreadable", "The file can't be read")),
      );
    };
    signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(file);
  });
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  /** For plain-text bodies such as a build log. */
  getText: (path: string) => request<string>("GET", path, undefined, false, true),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  put: <T>(path: string, body: unknown, opts?: { keepalive?: boolean }) => request<T>("PUT", path, body, opts?.keepalive),
  /** Raw file bytes as the request body (the upload route). */
  putFile: <T>(path: string, file: Blob) => request<T>("PUT", path, file),
  postFile,
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  del: (path: string) => request<void>("DELETE", path),
};
