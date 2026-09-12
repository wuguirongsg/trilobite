import { create } from "zustand";
import {
  createOrganismLabRun,
  fetchOrganismSnapshot,
  pauseOrganism,
  resumeOrganism,
  setOrganismConfig,
  type OrganismLabRun,
  type OrganismSnapshot,
} from "../lib/organism";

interface OrganismStore {
  snapshot: OrganismSnapshot | null;
  loading: boolean;
  busy: boolean;
  error: string | null;
  lastLabRun: OrganismLabRun | null;
  refresh: () => Promise<void>;
  setEnabled: (enabled: boolean) => Promise<void>;
  pause: () => Promise<void>;
  resume: () => Promise<void>;
  runLab: (seed: number, steps: number) => Promise<void>;
}

let refreshInFlight: Promise<void> | null = null;

export const useOrganismStore = create<OrganismStore>((set) => ({
  snapshot: null,
  loading: false,
  busy: false,
  error: null,
  lastLabRun: null,
  refresh: async () => {
    if (refreshInFlight) return refreshInFlight;
    set({ loading: true });
    refreshInFlight = fetchOrganismSnapshot()
      .then((snapshot) => {
        set({ snapshot, error: null });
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
  setEnabled: async (enabled) => {
    set({ busy: true, error: null });
    try {
      const snapshot = await setOrganismConfig(enabled);
      set({ snapshot });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ busy: false });
    }
  },
  pause: async () => {
    set({ busy: true, error: null });
    try {
      set({ snapshot: await pauseOrganism() });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ busy: false });
    }
  },
  resume: async () => {
    set({ busy: true, error: null });
    try {
      set({ snapshot: await resumeOrganism() });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ busy: false });
    }
  },
  runLab: async (seed, steps) => {
    set({ busy: true, error: null });
    try {
      set({ lastLabRun: await createOrganismLabRun(seed, steps) });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ busy: false });
    }
  },
}));
