import { Check, Loader2, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import type { ProjectChangeProposal } from "../../types";

/** 项目概览：待审 ProjectChangeProposal 队列（feat-125）。 */
export function ProposalReviewQueue({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const [items, setItems] = useState<ProjectChangeProposal[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rows = await api.listProjectChangeProposals(projectId, "pending");
      setItems(rows);
    } catch (e) {
      setError(String(e));
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    void import("@tauri-apps/api/event").then(({ listen }) =>
      listen("inknote:projects-changed", () => {
        void reload();
      }).then((fn) => {
        unlisten = fn;
      }),
    );
    return () => {
      unlisten?.();
    };
  }, [reload]);

  async function approve(id: string) {
    setBusyId(id);
    setError(null);
    try {
      await api.approveProjectChangeProposal(projectId, id);
      await onChanged();
      await reload();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusyId(null);
    }
  }

  async function reject(id: string) {
    setBusyId(id);
    setError(null);
    try {
      await api.rejectProjectChangeProposal(projectId, id);
      await reload();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusyId(null);
    }
  }

  if (loading && items.length === 0) {
    return (
      <section>
        <h2 className="text-base font-semibold text-on-surface">{t("project.proposals.title")}</h2>
        <div className="mt-3 flex items-center gap-2 rounded-xl border border-outline-variant/20 px-4 py-4 text-xs text-on-surface-variant">
          <Loader2 size={14} className="animate-spin" />
          {t("common.loading")}
        </div>
      </section>
    );
  }

  if (items.length === 0 && !error) return null;

  return (
    <section>
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-on-surface">{t("project.proposals.title")}</h2>
        <span className="text-xs text-on-surface-variant/50">
          {t("project.proposals.pending_count", { count: items.length })}
        </span>
      </div>
      {error && (
        <div className="mt-2 rounded-lg border border-error/20 bg-error/5 px-3 py-2 text-xs text-error">
          {error}
        </div>
      )}
      <div className="mt-3 space-y-2">
        {items.map((p) => (
          <div
            key={p.id}
            className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest px-4 py-3"
          >
            <div className="text-sm text-on-surface line-clamp-2">{p.reason || p.id}</div>
            <div className="mt-1 space-y-0.5 text-2xs text-on-surface-variant/55">
              {p.operations.map((op, idx) => {
                const patch = (op.patch ?? {}) as Record<string, unknown>;
                const title =
                  typeof patch.title === "string"
                    ? patch.title
                    : typeof patch.summary === "string"
                      ? patch.summary
                      : "";
                return (
                  <div key={`${p.id}-${idx}`} className="truncate">
                    {op.kind}
                    {op.targetId ? ` · ${op.targetId.slice(0, 8)}` : ""}
                    {title ? ` → ${title}` : ""}
                  </div>
                );
              })}
              <div>
                {t("project.proposals.ops_count", { count: p.operations.length })}
                {" · "}
                {new Date(p.createdAt).toLocaleString()}
              </div>
            </div>
            <div className="mt-2 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busyId === p.id}
                onClick={() => void approve(p.id)}
                className="inline-flex h-8 items-center gap-1 rounded-lg bg-primary px-2.5 text-2xs font-medium text-on-primary disabled:opacity-50"
              >
                <Check size={12} />
                {t("project.proposals.approve")}
              </button>
              <button
                type="button"
                disabled={busyId === p.id}
                onClick={() => void reject(p.id)}
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-outline-variant/30 px-2.5 text-2xs text-on-surface-variant disabled:opacity-50"
              >
                <X size={12} />
                {t("project.proposals.reject")}
              </button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
