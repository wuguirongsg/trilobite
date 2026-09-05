import { create } from "zustand";
import { fetchAutonomySnapshot, type AutonomySnapshot } from "../lib/autonomy";

interface AutonomyStore {
  snapshot: AutonomySnapshot | null;
  loading: boolean;
  error: string | null;
  refreshedAt: number | null;
  refresh: () => Promise<void>;
}

let refreshInFlight: Promise<void> | null = null;

export const useAutonomyStore = create<AutonomyStore>((set) => ({
  snapshot: null,
  loading: false,
  error: null,
  refreshedAt: null,
  refresh: async () => {
    if (refreshInFlight) return refreshInFlight;
    set({ loading: true });
    refreshInFlight = fetchAutonomySnapshot()
      .then((snapshot) => {
        set({ snapshot, error: null, refreshedAt: Date.now() });
      })
      .catch((error: unknown) => {
        set({ snapshot: null, error: String(error) });
      })
      .finally(() => {
        set({ loading: false });
        refreshInFlight = null;
      });
    return refreshInFlight;
  },
}));

