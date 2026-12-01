import { create } from "zustand";

export type ConnectionState = "connected" | "reconnecting" | "down";

interface ConnectionStore {
  state: ConnectionState;
  /** `"socket"` when the live-event socket closed; no argument for a failed API request. */
  reportFailure: (source?: "socket") => void;
  reportSuccess: () => void;
}

const PING_GAP_MS = 1000;
const PING_TIMEOUT_MS = 1000;

let socketClosed = false;
let checking = false;
let generation = 0; // invalidates a check that reportSuccess() has overtaken

async function ping(): Promise<boolean> {
  try {
    const r = await fetch("/api/v1/app/status", { signal: AbortSignal.timeout(PING_TIMEOUT_MS) });
    return r.ok;
  } catch {
    return false;
  }
}

export const useConnection = create<ConnectionStore>((set, get) => {
  async function check() {
    checking = true;
    const mine = generation;
    try {
      for (let i = 0; i < 2; i++) {
        if (i > 0) await new Promise((r) => setTimeout(r, PING_GAP_MS));
        if (mine !== generation) return;
        if (await ping()) {
          if (mine === generation && !socketClosed) set({ state: "connected" });
          return;
        }
        if (mine !== generation) return;
      }
      if (socketClosed) set({ state: "down" });
    } finally {
      checking = false;
    }
  }

  return {
    state: "connected",
    reportFailure: (source) => {
      if (source === "socket") socketClosed = true;
      if (get().state === "connected") set({ state: "reconnecting" });
      if (!checking && get().state !== "down") void check();
    },
    reportSuccess: () => {
      socketClosed = false;
      generation++;
      checking = false;
      set({ state: "connected" });
    },
  };
});
