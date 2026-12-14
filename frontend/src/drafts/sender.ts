import { useConnection } from "../stores/connection";

/** Spec 9: a draft goes 1 s after the last edit, and no later than 5 s after the first unsent one. */
export const IDLE_MS = 1000;
export const MAX_WAIT_MS = 5000;
/** The k-th failure in a row waits RETRY_MS[min(k-1, 5)] before the next try; a success, a new edit or a reconnect starts over. */
export const RETRY_MS: readonly number[] = [1000, 2000, 4000, 8000, 16000, 30000];
/** How long flushAll() waits for the requests. */
export const FLUSH_ALL_TIMEOUT_MS = 4000;

export interface DraftSenderOptions {
  /** Stores one draft. `keepalive` is set when the page is going away. */
  put: (path: string, text: string, keepalive?: boolean) => Promise<void>;
  now?: () => number;
  onSent?: (path: string, at: number) => void;
  onFailed?: (path: string, error: unknown) => void;
}

export interface DraftSender {
  /** The text of `path` changed; it is sent by the timing rules. */
  edited: (path: string, text: string) => void;
  /** Sends now what is pending, for one path or all of them. */
  flush: (path?: string, keepalive?: boolean) => void;
  /**
   * Sends everything pending and waits for every request to finish (or `timeoutMs`).
   * True when nothing is pending or in flight afterwards, i.e. it is safe to leave the page.
   */
  flushAll: (timeoutMs?: number) => Promise<boolean>;
  /** Drops the pending text of `path` (a save is about to write it) and resolves when no draft request for it is in flight. */
  discard: (path: string) => Promise<void>;
  dispose: () => void;
}

interface Entry {
  pending: string | undefined;
  firstAt: number | undefined;
  timer: ReturnType<typeof setTimeout> | null;
  inFlight: Promise<void> | null;
  /** The timer fired, or a flush came, while a request was in flight: send as soon as it returns. */
  due: boolean;
  keepalive: boolean;
  /** Bumped by discard(), so a failure that returns afterwards doesn't bring old text back. */
  generation: number;
  /** Failed sends in a row; picks the wait before the next try. */
  failures: number;
}

/** Never blocks typing: edits only record the text; requests run on timers, one per path at a time. */
export function createDraftSender({ put, now = Date.now, onSent, onFailed }: DraftSenderOptions): DraftSender {
  const entries = new Map<string, Entry>();
  let disposed = false;

  function entry(path: string): Entry {
    let e = entries.get(path);
    if (!e) {
      e = { pending: undefined, firstAt: undefined, timer: null, inFlight: null, due: false, keepalive: false, generation: 0, failures: 0 };
      entries.set(path, e);
    }
    return e;
  }

  function clearTimer(e: Entry) {
    if (e.timer) clearTimeout(e.timer);
    e.timer = null;
  }

  function schedule(path: string, e: Entry, delay?: number) {
    clearTimer(e);
    if (e.pending === undefined || disposed) return;
    const t = now();
    const wait = delay ?? Math.max(0, Math.min(t + IDLE_MS, (e.firstAt ?? t) + MAX_WAIT_MS) - t);
    e.timer = setTimeout(() => send(path), wait);
  }

  function send(path: string, keepalive = false) {
    const e = entries.get(path);
    if (!e) return;
    clearTimer(e);
    if (e.pending === undefined) return;
    if (e.inFlight) {
      e.due = true;
      e.keepalive ||= keepalive;
      return;
    }
    // Down: the request would fail. The text stays pending; reconnecting flushes it.
    if (useConnection.getState().state === "down") return;
    const text = e.pending;
    const generation = e.generation;
    e.pending = undefined;
    e.firstAt = undefined;
    e.due = false;
    e.keepalive = false;
    let failed = false;
    e.inFlight = put(path, text, keepalive)
      .then(
        () => {
          e.failures = 0;
          onSent?.(path, now());
        },
        (err: unknown) => {
          failed = true;
          e.failures++;
          onFailed?.(path, err);
          if (e.pending === undefined && e.generation === generation) {
            e.pending = text;
            e.firstAt = now();
          }
        },
      )
      .finally(() => {
        e.inFlight = null;
        if (e.pending !== undefined) {
          if (e.due) send(path, e.keepalive);
          else if (failed) schedule(path, e, RETRY_MS[Math.min(e.failures - 1, RETRY_MS.length - 1)]);
        }
        if (disposed) stopWhenDone();
      });
  }

  function flush(path?: string, keepalive = false) {
    for (const p of path === undefined ? [...entries.keys()] : [path]) send(p, keepalive);
  }

  const busy = () => [...entries.values()].some((e) => e.pending !== undefined || e.inFlight);
  const settled = () => Promise.all([...entries.values()].map((e) => e.inFlight)).then(() => {});

  async function flushAll(timeoutMs = FLUSH_ALL_TIMEOUT_MS) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<void>((r) => (timer = setTimeout(r, timeoutMs)));
    const work = (async () => {
      flush();
      await settled();
      flush(); // text that came due while a request was in flight
      await settled();
    })();
    await Promise.race([work, timeout]);
    clearTimeout(timer);
    return !busy();
  }

  const onBlur = () => flush();
  const onPageHide = () => flush(undefined, true);
  window.addEventListener("blur", onBlur);
  window.addEventListener("pagehide", onPageHide);
  // Events are not replayed after a drop, and drafts that failed meanwhile are waiting: send them now.
  let unsubscribe: (() => void) | null = useConnection.subscribe((s, prev) => {
    if (s.state === "connected" && prev.state !== "connected") {
      for (const e of entries.values()) e.failures = 0;
      flush();
    }
    if (disposed) stopWhenDone();
  });
  /** After dispose, the reconnect hook stays until every pending draft has gone. */
  function stopWhenDone() {
    if ([...entries.values()].some((e) => e.pending !== undefined)) return;
    unsubscribe?.();
    unsubscribe = null;
  }

  return {
    edited(path, text) {
      if (disposed) return;
      const e = entry(path);
      e.pending = text;
      e.failures = 0;
      e.firstAt ??= now();
      schedule(path, e);
    },
    flush,
    flushAll,
    async discard(path) {
      const e = entries.get(path);
      if (!e) return;
      clearTimer(e);
      e.pending = undefined;
      e.firstAt = undefined;
      e.due = false;
      e.generation++;
      await e.inFlight;
    },
    /** Stops the timers and listeners. Text already pending still goes: after an in-flight request, or on reconnect. */
    dispose() {
      disposed = true;
      for (const e of entries.values()) clearTimer(e);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("pagehide", onPageHide);
      stopWhenDone();
    },
  };
}
