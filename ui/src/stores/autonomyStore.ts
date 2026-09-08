import { create } from "zustand";
import {
  fetchAutonomySnapshot,
  feedbackAutonomyAttention,
  setAutonomyInterests,
  transitionAutonomyGoal,
  type AutonomySnapshot,
} from "../lib/autonomy";

interface AutonomyStore {
  snapshot: AutonomySnapshot | null;
  loading: boolean;
  error: string | null;
  refreshedAt: number | null;
  goalActionId: string | null;
  refresh: () => Promise<void>;
  transitionGoal: (goalId: string, action: "pause" | "resume" | "dismiss") => Promise<void>;
  feedbackAttention: (itemId: string, action: "adopt" | "ignore") => Promise<void>;
  setInterests: (topics: string[]) => Promise<void>;
}

let refreshInFlight: Promise<void> | null = null;

export const useAutonomyStore = create<AutonomyStore>((set) => ({
  snapshot: null,
  loading: false,
  error: null,
  refreshedAt: null,
  goalActionId: null,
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
  transitionGoal: async (goalId, action) => {
    set({ goalActionId: goalId, error: null });
    try {
      const snapshot = await transitionAutonomyGoal(goalId, action);
      set({ snapshot, refreshedAt: Date.now() });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ goalActionId: null });
    }
  },
  feedbackAttention: async (itemId, action) => {
    set({ goalActionId: itemId, error: null });
    try {
      const snapshot = await feedbackAutonomyAttention(itemId, action);
      set({ snapshot, refreshedAt: Date.now() });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ goalActionId: null });
    }
  },
  setInterests: async (topics) => {
    set({ loading: true, error: null });
    try {
      const snapshot = await setAutonomyInterests(topics);
      set({ snapshot, refreshedAt: Date.now() });
    } catch (error) {
      set({ error: String(error) });
    } finally {
      set({ loading: false });
    }
  },
}));
