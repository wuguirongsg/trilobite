import { CheckCircle2, FileText, LoaderCircle, RefreshCw, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { noteOperationRequest, type NoteOperation } from "../../lib/noteOperations";

const ACTIVE = new Set(["queued", "running"]);

export function NoteOperationCard({ operationId }: { operationId: string }) {
  const [operation, setOperation] = useState<NoteOperation | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let disposed = false;
    const load = async () => {
      try {
        const next = await noteOperationRequest<NoteOperation>(operationId);
        if (!disposed) {
          setOperation(next);
          setError("");
        }
      } catch (err) {
        if (!disposed) setError(err instanceof Error ? err.message : "任务状态读取失败");
      }
    };
    void load();
    const timer = window.setInterval(() => {
      if (!disposed && (!operation || ACTIVE.has(operation.status))) void load();
    }, 1200);
    return () => { disposed = true; window.clearInterval(timer); };
  }, [operationId, operation?.status]);

  const act = async (action: "cancel" | "retry" | "apply") => {
    setBusy(true);
    try {
      const next = await noteOperationRequest<NoteOperation>(operationId, action);
      setOperation(next);
      if (action === "apply" && next.status === "completed") {
        window.dispatchEvent(new CustomEvent("inknote:notes-changed"));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "任务操作失败");
    } finally { setBusy(false); }
  };

  if (!operation) return <div className="rounded-lg border border-outline-variant/25 px-3 py-2 text-xs text-on-surface-variant">{error || "正在创建笔记任务…"}</div>;
  const progress = operation.total_units ? `${operation.completed_units}/${operation.total_units}` : "准备中";
  const isTransform = operation.kind === "transform";
  const title = isTransform ? "长笔记编辑任务" : "长笔记分析任务";

  return (
    <section className="max-w-[92%] rounded-lg border border-primary/25 bg-primary/5 px-3 py-2.5 text-sm text-on-surface space-y-2">
      <div className="flex items-center gap-2 font-medium">
        {ACTIVE.has(operation.status) ? <LoaderCircle size={15} className="animate-spin text-primary" /> : operation.status === "completed" ? <CheckCircle2 size={15} className="text-emerald-500" /> : <FileText size={15} className="text-primary" />}
        <span>{title}</span><span className="ml-auto text-xs font-normal text-on-surface-variant">{progress}</span>
      </div>
      <p className="text-xs text-on-surface-variant line-clamp-2">{operation.instruction}</p>
      {operation.status === "ready_to_apply" && <p className="text-xs text-primary">草稿已就绪，确认后才会写入笔记。</p>}
      {operation.result && <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-surface-container-lowest p-2 text-xs">{operation.result}</pre>}
      {(operation.error || error) && <p className="text-xs text-error">{operation.error || error}</p>}
      <div className="flex gap-2">
        {ACTIVE.has(operation.status) && <button disabled={busy} onClick={() => void act("cancel")} className="text-xs text-on-surface-variant hover:text-error">取消</button>}
        {operation.status === "ready_to_apply" && <button disabled={busy} onClick={() => void act("apply")} className="rounded bg-primary px-2 py-1 text-xs text-on-primary">确认应用</button>}
        {["failed", "cancelled", "conflict"].includes(operation.status) && <button disabled={busy} onClick={() => void act("retry")} className="flex items-center gap-1 text-xs text-primary"><RefreshCw size={12} />重试</button>}
        {operation.status === "conflict" && <span className="flex items-center gap-1 text-xs text-error"><XCircle size={12} />笔记已被修改</span>}
      </div>
    </section>
  );
}
