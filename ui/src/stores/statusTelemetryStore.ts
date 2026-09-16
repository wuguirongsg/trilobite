import { create } from "zustand";
import { api, type StatusTelemetry } from "../lib/tauri";

interface StatusTelemetryStore {
  snapshot: StatusTelemetry | null;
  refresh: (filePath?: string | null) => Promise<void>;
}

let refreshInFlight: Promise<void> | null = null;

export function formatLatencyMs(ms: number | null | undefined): string {
  return ms == null ? "—" : `${ms}ms`;
}

export function formatCpuPct(pct: number | null | undefined): string {
  if (pct == null || Number.isNaN(pct)) return "—";
  return `${Math.max(0, pct).toFixed(1)}%`;
}

export function formatMemoryMb(mb: number | null | undefined): string {
  return mb == null ? "—" : `${mb} MB`;
}

export const useStatusTelemetryStore = create<StatusTelemetryStore>((set) => ({
  snapshot: null,
  refresh: async (filePath) => {
    if (refreshInFlight) return refreshInFlight;
    refreshInFlight = api
      .getStatusTelemetry(filePath ?? undefined)
      .then((snapshot) => {
        set({ snapshot });
      })
      .catch(() => {
        set({ snapshot: null });
      })
      .finally(() => {
        refreshInFlight = null;
      });
    return refreshInFlight;
  },
}));
