import { windowId } from "../agent/window";
import { useConnection } from "../stores/connection";
import type { EventOf, StudioEvent, StudioEventType } from "./types";

const DELAYS_MS = [500, 1000, 2000, 4000, 5000];

type Handler<T extends StudioEventType> = (event: EventOf<T>) => void;

export function createEvents() {
  const handlers = new Map<string, Set<(e: StudioEvent) => void>>();
  let socket: WebSocket | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let attempt = 0;
  let wanted = false;
  let logged = false;

  function open() {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    // The window id lets the backend forget this window's open files when its socket closes.
    const ws = new WebSocket(`${scheme}://${location.host}/ws?window=${windowId()}`);
    socket = ws;
    ws.onopen = () => {
      attempt = 0;
      useConnection.getState().reportSuccess();
    };
    ws.onmessage = (e) => {
      let event: StudioEvent;
      try {
        event = JSON.parse(e.data as string);
      } catch {
        return;
      }
      if (typeof event !== "object" || event === null || Array.isArray(event)) return;
      // One handler that throws must not stop the others.
      handlers.get(event.type)?.forEach((h) => {
        try {
          h(event);
        } catch (err) {
          if (!logged) console.error("An event handler failed", err);
          logged = true;
        }
      });
    };
    ws.onclose = () => {
      if (socket !== ws) return;
      socket = null;
      if (!wanted) return;
      useConnection.getState().reportFailure("socket");
      const delay = DELAYS_MS[Math.min(attempt, DELAYS_MS.length - 1)];
      attempt++;
      timer = setTimeout(open, delay);
    };
  }

  return {
    subscribe<T extends StudioEventType>(type: T, handler: Handler<T>): () => void {
      let set = handlers.get(type);
      if (!set) handlers.set(type, (set = new Set()));
      const h = handler as (e: StudioEvent) => void;
      set.add(h);
      return () => {
        set.delete(h);
      };
    },
    /** Opens the single socket (idempotent) and keeps it open, reconnecting with back-off. */
    connect() {
      if (wanted) return;
      wanted = true;
      open();
    },
    disconnect() {
      wanted = false;
      if (timer) clearTimeout(timer);
      timer = null;
      const ws = socket;
      socket = null;
      ws?.close();
    },
  };
}

export const events = createEvents();
