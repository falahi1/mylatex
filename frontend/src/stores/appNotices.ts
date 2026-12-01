import { create } from "zustand";
import { api } from "../api/client";
import type { AppNotice, AppStatus } from "../api/types";

interface AppNoticesStore {
  /** The start-up notices of GET /app/status. */
  notices: AppNotice[];
  /** Codes the user dismissed; they stay dismissed until the window is reloaded. */
  dismissed: string[];
  /** Why this window left its project (another window removed or deleted it); an info banner until dismissed. */
  gone: string | null;
  load: () => Promise<void>;
  dismiss: (code: string) => void;
}

export const useAppNotices = create<AppNoticesStore>((set) => ({
  notices: [],
  dismissed: [],
  gone: null,
  load: async () => {
    const status = await api.get<AppStatus>("/app/status");
    set({ notices: status.notices });
  },
  dismiss: (code) => set((s) => ({ dismissed: [...s.dismissed, code] })),
}));
