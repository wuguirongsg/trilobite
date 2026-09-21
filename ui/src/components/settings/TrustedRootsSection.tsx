import { useEffect, useState } from "react";
import { ShieldCheck, Trash2, Plus, Sparkles, AlertTriangle } from "lucide-react";
import {
  addTrustedRoot,
  fetchTrustedRootCandidates,
  fetchTrustedRoots,
  removeTrustedRoot,
  trustedRootsErrorReason,
  type TrustedRoot,
  type TrustedRootCandidate,
} from "../../lib/tools/trustedRoots";

export function TrustedRootsSection() {
  const [roots, setRoots] = useState<TrustedRoot[]>([]);
  const [candidates, setCandidates] = useState<TrustedRootCandidate[]>([]);
  const [input, setInput] = useState("");
  const [scope, setScope] = useState<TrustedRoot["scope"]>("rw");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setError("");
    try {
      const [r, c] = await Promise.all([fetchTrustedRoots(), fetchTrustedRootCandidates()]);
      setRoots(r);
      setCandidates(c);
    } catch (e) {
      const reason = trustedRootsErrorReason(e);
      if (reason === "not_started" || reason === "no_port") {
        setError(String(e));
      } else {
        setError(String(e));
      }
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleAdd(path: string, rootScope: TrustedRoot["scope"]) {
    setBusy(true);
    setError("");
    try {
      await addTrustedRoot(path, rootScope);
      setInput("");
      await load();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove(path: string) {
    setBusy(true);
    try {
      await removeTrustedRoot(path);
      await load();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2">
        <ShieldCheck size={16} className="text-emerald-600" />
        <h3 className="text-sm font-semibold text-on-surface">可信工作根</h3>
      </div>
      <p className="text-xs text-on-surface-variant/70 leading-relaxed">
        可信根是「预授权」边界：仅影响智能体读写文件与执行命令时的<strong>逐次授权</strong>判定。
        根内目录可被智能体读取，scope=rw 还可写入，且其内执行脚本命令（如 pnpm test）无需逐次授权；
        只读命令（ls、cat、git status…）在任意目录均免授权。
        <span className="block mt-1 text-amber-600">
          ⚠️ 命令白名单是启发式匹配，<strong>并非沙箱</strong>，不会阻止命令读取父目录、写工作区外路径或联网。
        </span>
        <span className="block mt-1">
          可信根<strong>不会</strong>替你完成网站或 SSH 的登录：需要账号密码的网站登录/验证码、SSH 主机密钥与
          <code className="mx-0.5 rounded bg-surface-container px-1">sudo</code>
          提权仍须你本人在场完成，密码不会被交给智能体。此边界不可由可信根放宽。
        </span>
      </p>

      {error && (
        <div className="flex items-start gap-2 rounded-lg bg-red-50 p-2 text-xs text-red-700">
          <AlertTriangle size={14} className="mt-0.5 flex-shrink-0" />
          <span className="break-all">{error}</span>
        </div>
      )}

      <div className="flex gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="绝对路径，例如 /Users/me/sourceCode/proj"
          className="flex-1 rounded-lg border border-outline-variant/40 bg-surface-container px-3 py-1.5 text-xs"
        />
        <select
          value={scope}
          onChange={(e) => setScope(e.target.value as TrustedRoot["scope"])}
          className="rounded-lg border border-outline-variant/40 bg-surface-container px-2 py-1.5 text-xs"
        >
          <option value="rw">读写</option>
          <option value="ro">只读</option>
        </select>
        <button
          disabled={busy || !input.trim()}
          onClick={() => void handleAdd(input.trim(), scope)}
          className="flex items-center gap-1 rounded-lg bg-primary px-3 py-1.5 text-xs text-on-primary disabled:opacity-40"
        >
          <Plus size={13} /> 添加
        </button>
      </div>

      {roots.length === 0 ? (
        <p className="text-xs text-on-surface-variant/50">尚未配置可信根（默认拒绝所有非工作区路径）。</p>
      ) : (
        <ul className="space-y-1.5">
          {roots.map((r) => (
            <li
              key={r.path}
              className="flex items-center justify-between gap-2 rounded-lg border border-outline-variant/25 bg-surface-container-low px-3 py-2"
            >
              <div className="min-w-0">
                <div className="truncate text-xs font-mono text-on-surface">{r.path}</div>
                <div className="flex items-center gap-2 text-2xs text-on-surface-variant/60">
                  <span>{r.scope === "rw" ? "读写" : "只读"}</span>
                  <span>·</span>
                  <span>{r.source === "suggested" ? "建议（未生效）" : "用户确认"}</span>
                  {!r.active && <span className="text-amber-600">· 未生效</span>}
                </div>
              </div>
              <button
                disabled={busy}
                onClick={() => void handleRemove(r.path)}
                className="flex-shrink-0 rounded p-1 text-on-surface-variant/60 hover:text-red-600"
                title="移除"
              >
                <Trash2 size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}

      {candidates.length > 0 && (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1.5 text-2xs font-medium text-on-surface-variant/70">
            <Sparkles size={12} /> 建议（需手动确认，不会自动生效）
          </div>
          {candidates.map((c) => (
            <div
              key={c.path}
              className="flex items-center justify-between gap-2 rounded-lg border border-dashed border-outline-variant/30 px-3 py-1.5"
            >
              <div className="min-w-0">
                <div className="truncate text-xs font-mono text-on-surface-variant">{c.path}</div>
                <div className="text-2xs text-on-surface-variant/50">{c.reason}</div>
              </div>
              <div className="flex flex-shrink-0 items-center gap-1">
                <button
                  disabled={busy}
                  onClick={() => void handleAdd(c.path, "ro")}
                  className="rounded border border-outline-variant/40 px-2 py-0.5 text-2xs hover:bg-surface-container"
                >
                  加入（只读）
                </button>
                <button
                  disabled={busy}
                  onClick={() => void handleAdd(c.path, "rw")}
                  className="rounded border border-outline-variant/40 px-2 py-0.5 text-2xs hover:bg-surface-container"
                >
                  加入（读写）
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
