/**
 * LatexExportDialog — LaTeX / PDF 导出进度对话框
 *
 * 交互流程：
 * 1. 打开对话框，用户选择编译器 + 保存目录
 * 2. 点击「开始导出」→ 调 Rust get_note_latex_info 读取笔记元信息
 * 3. 向 sidecar POST /export/latex/stream，订阅 SSE 进度流
 * 4. SSE result 到来 → 调 Rust export_latex_save 将文件拷贝到用户目录
 * 5. 展示「打开 PDF」「打开 .tex」「在 Finder 中显示」按钮
 */

import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { open as shellOpen } from "@tauri-apps/plugin-shell";
import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle,
  ChevronRight,
  FileCode2,
  FileText,
  FolderOpen,
  Loader2,
  X,
} from "lucide-react";
import { api } from "../lib/tauri";
import { preRenderDiagramsInBody } from "../lib/htmlExport";

// ── 类型 ──────────────────────────────────────────────────────────────────────

type Step =
  | "pandoc"
  | "images"
  | "llm"
  | "compile"
  | "done"
  | "error";

interface ProgressItem {
  step: Step | string;
  msg: string;
  status: "running" | "done" | "error";
}

interface ExportResult {
  tex_path: string;
  pdf_path: string;
  log: string;
}

interface Props {
  noteId: string;
  noteTitle: string;
  onClose: () => void;
}

// ── 步骤图标 ──────────────────────────────────────────────────────────────────

const stepLabel: Record<string, string> = {
  pandoc: "Pandoc 转换",
  images: "处理图片",
  llm: "LLM 增强",
  compile: "LaTeX 编译",
  done: "完成",
  error: "错误",
};

// ── 组件 ──────────────────────────────────────────────────────────────────────

export function LatexExportDialog({ noteId, noteTitle, onClose }: Props) {
  const [compiler, setCompiler] = useState<"xelatex" | "pdflatex">("xelatex");
  const [useLlm, setUseLlm] = useState(true);
  const [saveDir, setSaveDir] = useState("");
  const [status, setStatus] = useState<
    "idle" | "exporting" | "done" | "error"
  >("idle");
  const [progress, setProgress] = useState<ProgressItem[]>([]);
  const [result, setResult] = useState<ExportResult | null>(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [compileLogs, setCompileLogs] = useState("");
  const [latexEnvironment, setLatexEnvironment] = useState<{
    status: string;
    message: string;
    compiler?: string;
  } | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const progressEndRef = useRef<HTMLDivElement>(null);

  // 自动滚动到最新进度
  useEffect(() => {
    progressEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [progress]);

  const checkLatexEnvironment = async (force = false) => {
    try {
      const port = await api.getSidecarPort();
      if (!port) throw new Error("Sidecar 未启动");
      const response = await fetch(`http://127.0.0.1:${port}/latex/environment?force=${force}`);
      if (!response.ok) throw new Error(`检测失败（HTTP ${response.status}）`);
      setLatexEnvironment(await response.json());
    } catch (error) {
      setLatexEnvironment({ status: "broken", message: String(error) });
    }
  };

  useEffect(() => {
    void checkLatexEnvironment();
  }, []);

  const handlePickDir = async () => {
    const dir = await openDialog({ directory: true, title: "选择保存目录" });
    if (dir) setSaveDir(dir as string);
  };

  const addProgress = (step: string, msg: string, s: ProgressItem["status"] = "running") => {
    setProgress((prev) => {
      // 同一 step 的最后一条更新为 done，然后追加新的
      const last = prev[prev.length - 1];
      if (last && last.step === step && last.status === "running") {
        return [...prev.slice(0, -1), { step, msg, status: s }];
      }
      // 将上一条同 step 的 running 改为 done
      const updated = prev.map((p) =>
        p.step === step && p.status === "running"
          ? { ...p, status: "done" as const }
          : p
      );
      return [...updated, { step, msg, status: s }];
    });
  };

  const handleExport = async () => {
    if (latexEnvironment && latexEnvironment.status !== "ready") {
      setErrorMsg(latexEnvironment.message || "本机 LaTeX 环境未就绪，请先重新检测或完成安装。");
      return;
    }
    if (!saveDir) {
      setErrorMsg("请先选择保存目录");
      return;
    }

    setStatus("exporting");
    setProgress([]);
    setResult(null);
    setErrorMsg("");
    setCompileLogs("");

    const abort = new AbortController();
    abortRef.current = abort;

    try {
      // 1. 读取笔记与元信息，预渲染 Mermaid / D2 / SQL-query 图表
      const note = await api.getNote(noteId);
      const preprocessedBody = await preRenderDiagramsInBody(
        note.body ?? "",
        note.front_matter.blocknote_content,
        "latex"
      );
      const info = await api.getNoteLatexInfo(noteId);

      // 2. 获取 sidecar 端口
      const port = await api.getSidecarPort();
      if (!port) throw new Error("Sidecar 未启动，请检查设置中的 AI 配置");

      // 3. POST → SSE
      const body = JSON.stringify({
        ...info,
        markdown_body: preprocessedBody,
        compiler,
        use_llm_enhance: useLlm,
      });

      const response = await fetch(
        `http://127.0.0.1:${port}/export/latex/stream`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body,
          signal: abort.signal,
        }
      );

      if (!response.ok) {
        throw new Error(`sidecar 返回 HTTP ${response.status}`);
      }

      // 4. 读取 SSE 流
      const reader = response.body!.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "message";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (line.startsWith("event: ")) {
            currentEvent = line.slice(7).trim();
          } else if (line.startsWith("data: ")) {
            const rawData = line.slice(6).trim();
            try {
              const data = JSON.parse(rawData);

              if (currentEvent === "progress") {
                addProgress(data.step, data.msg, "running");
              } else if (currentEvent === "result") {
                // 无 PDF 的 result 视为失败（兼容旧 sidecar）
                if (!data.pdf_path) {
                  addProgress(
                    "error",
                    "编译未生成 PDF，.tex 已保留可手动修复。",
                    "error"
                  );
                  setErrorMsg("编译未生成 PDF");
                  setCompileLogs(data.log || "");
                  if (data.tex_path) {
                    try {
                      const saved = await api.exportLatexSave(
                        data.tex_path,
                        "",
                        saveDir,
                        info.note_title,
                      );
                      setResult({
                        tex_path: saved.tex_path,
                        pdf_path: "",
                        log: data.log || "",
                      });
                    } catch { /* ignore */ }
                  }
                  setStatus("error");
                } else {
                  // 把最后一个 running 改为 done
                  setProgress((prev) =>
                    prev.map((p) =>
                      p.status === "running" ? { ...p, status: "done" } : p
                    )
                  );
                  addProgress("done", "编译完成，正在保存文件…", "done");
                  setCompileLogs(data.log || "");

                  // 5. 拷贝到用户目录（Rust）
                  const saved = await api.exportLatexSave(
                    data.tex_path,
                    data.pdf_path,
                    saveDir,
                    info.note_title,
                  );
                  setResult({ ...data, ...saved });
                  setStatus("done");
                }
              } else if (currentEvent === "error") {
                addProgress("error", data.msg, "error");
                setErrorMsg(data.msg);
                setCompileLogs(data.log || "");
                if (data.errors?.length) {
                  setCompileLogs(
                    (prev) =>
                      prev + "\n\n错误摘要：\n" + data.errors.join("\n")
                  );
                }
                // 如果有 tex_path，仍然尝试保存 .tex
                if (data.tex_path) {
                  try {
                    const saved = await api.exportLatexSave(
                      data.tex_path,
                      "",
                      saveDir,
                      info.note_title,
                    );
                    setResult({ tex_path: saved.tex_path, pdf_path: "", log: data.log });
                  } catch { /* ignore */ }
                }
                setStatus("error");
              }
            } catch { /* ignore JSON parse errors */ }
            currentEvent = "message";
          }
        }
      }
    } catch (e: unknown) {
      if ((e as Error).name === "AbortError") return;
      addProgress("error", String(e), "error");
      setErrorMsg(String(e));
      setStatus("error");
    }
  };

  const handleCancel = () => {
    abortRef.current?.abort();
    onClose();
  };

  return (
    <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/40 backdrop-blur-sm">
      <div className="bg-surface border border-outline-variant/20 rounded-2xl shadow-2xl w-[520px] max-h-[85vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-outline-variant/15">
          <div className="flex items-center gap-2.5">
            <FileCode2 size={18} className="text-primary" />
            <span className="font-semibold text-[15px] text-on-surface">
              导出为 LaTeX / PDF
            </span>
            {noteTitle && (
              <span className="text-[12px] text-on-surface-variant font-normal max-w-[200px] truncate">
                ({noteTitle})
              </span>
            )}
          </div>
          <button
            onClick={handleCancel}
            className="text-on-surface-variant hover:text-on-surface transition-colors p-1 rounded-lg hover:bg-surface-container"
          >
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {/* 配置区 */}
          {status === "idle" && (
            <>
              {/* 编译器选择 */}
              <div className={`rounded-lg border px-3 py-2 text-[12px] ${
                latexEnvironment?.status === "ready"
                  ? "border-green-200 bg-green-50 text-green-700"
                  : "border-amber-200 bg-amber-50 text-amber-700"
              }`}>
                <div className="flex items-center justify-between gap-2">
                  <span>
                    {latexEnvironment?.status === "ready"
                      ? `本机 LaTeX / TikZ 已就绪${latexEnvironment.compiler ? `（${latexEnvironment.compiler}）` : ""}`
                      : latexEnvironment?.message || "正在检测本机 LaTeX / TikZ 环境…"}
                  </span>
                  <button
                    onClick={() => void checkLatexEnvironment(true)}
                    className="shrink-0 underline hover:no-underline"
                  >
                    重新检测
                  </button>
                </div>
              </div>

              <div>
                <label className="block text-[12px] font-medium text-on-surface-variant mb-1.5">
                  编译器
                </label>
                <div className="flex gap-2">
                  {(["xelatex", "pdflatex"] as const).map((c) => (
                    <button
                      key={c}
                      onClick={() => setCompiler(c)}
                      className={`flex-1 py-2 px-3 rounded-lg border text-[13px] font-medium transition-colors ${
                        compiler === c
                          ? "bg-primary/10 border-primary text-primary"
                          : "border-outline-variant/30 text-on-surface-variant hover:bg-surface-container"
                      }`}
                    >
                      {c}
                      {c === "xelatex" && (
                        <span className="ml-1.5 text-[10px] text-on-surface-variant font-normal">
                          推荐，支持中文
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              </div>

              {/* LLM 增强开关 */}
              <div className="flex items-center justify-between">
                <div>
                  <span className="text-[13px] text-on-surface">
                    LLM 优化导言区
                  </span>
                  <p className="text-[11px] text-on-surface-variant mt-0.5">
                    自动生成宏包配置与中文字体设置（约 2-4 秒）
                  </p>
                </div>
                <button
                  onClick={() => setUseLlm((v) => !v)}
                  className={`relative w-10 h-5.5 rounded-full transition-colors ${
                    useLlm ? "bg-primary" : "bg-outline-variant/40"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 w-4.5 h-4.5 rounded-full bg-white shadow transition-transform ${
                      useLlm ? "translate-x-5" : "translate-x-0.5"
                    }`}
                  />
                </button>
              </div>

              {/* 保存目录 */}
              <div>
                <label className="block text-[12px] font-medium text-on-surface-variant mb-1.5">
                  保存位置
                </label>
                <button
                  onClick={handlePickDir}
                  className="w-full flex items-center gap-2 px-3 py-2.5 rounded-lg border border-outline-variant/30 text-left hover:bg-surface-container transition-colors"
                >
                  <FolderOpen
                    size={14}
                    className="text-on-surface-variant flex-shrink-0"
                  />
                  <span
                    className={`text-[13px] truncate ${
                      saveDir
                        ? "text-on-surface"
                        : "text-on-surface-variant"
                    }`}
                  >
                    {saveDir || "点击选择目录…"}
                  </span>
                </button>
              </div>

              {errorMsg && (
                <div className="flex items-start gap-2 text-red-500 text-[12px] bg-red-50 dark:bg-red-950/20 rounded-lg px-3 py-2">
                  <AlertCircle size={13} className="mt-0.5 flex-shrink-0" />
                  {errorMsg}
                </div>
              )}
            </>
          )}

          {/* 进度列表 */}
          {(status === "exporting" || status === "done" || status === "error") && (
            <div className="space-y-1.5">
              <p className="text-[12px] font-medium text-on-surface-variant mb-2">
                导出进度
              </p>
              {progress.map((item, i) => (
                <div key={i} className="flex items-start gap-2.5">
                  {item.status === "running" ? (
                    <Loader2
                      size={13}
                      className="mt-0.5 flex-shrink-0 animate-spin text-primary"
                    />
                  ) : item.status === "done" ? (
                    <CheckCircle
                      size={13}
                      className="mt-0.5 flex-shrink-0 text-green-500"
                    />
                  ) : (
                    <AlertCircle
                      size={13}
                      className="mt-0.5 flex-shrink-0 text-red-500"
                    />
                  )}
                  <div>
                    <span
                      className={`text-[12px] ${
                        item.status === "error"
                          ? "text-red-500"
                          : "text-on-surface"
                      }`}
                    >
                      <span className="font-medium text-on-surface-variant">
                        {stepLabel[item.step] ?? item.step}
                      </span>{" "}
                      {item.msg}
                    </span>
                  </div>
                </div>
              ))}
              <div ref={progressEndRef} />
            </div>
          )}

          {/* 结果区域 */}
          {status === "done" && result && (
            <div className="space-y-2.5 border-t border-outline-variant/15 pt-4">
              <p className="text-[12px] font-medium text-green-600 dark:text-green-400 flex items-center gap-1.5">
                <CheckCircle size={13} />
                导出成功
              </p>
              <div className="flex gap-2 flex-wrap">
                {result.pdf_path && (
                  <button
                    onClick={() => shellOpen(result.pdf_path)}
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary text-white text-[12px] hover:bg-primary/90 transition-colors"
                  >
                    <FileText size={12} />
                    打开 PDF
                  </button>
                )}
                {result.tex_path && (
                  <button
                    onClick={() => shellOpen(result.tex_path)}
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-outline-variant/30 text-[12px] hover:bg-surface-container transition-colors"
                  >
                    <FileCode2 size={12} />
                    打开 .tex
                  </button>
                )}
                <button
                  onClick={() =>
                    shellOpen(result.pdf_path || result.tex_path)
                  }
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-outline-variant/30 text-[12px] hover:bg-surface-container transition-colors"
                >
                  <FolderOpen size={12} />
                  在 Finder 中显示
                </button>
              </div>
            </div>
          )}

          {/* 错误详情（编译日志） */}
          {(status === "error") && compileLogs && (
            <details className="border border-red-200 dark:border-red-900/40 rounded-lg overflow-hidden">
              <summary className="px-3 py-2 text-[12px] text-red-600 dark:text-red-400 font-medium cursor-pointer select-none hover:bg-red-50 dark:hover:bg-red-950/20 flex items-center gap-1.5">
                <ChevronRight size={12} className="transition-transform [[open]_&]:rotate-90" />
                查看编译日志
              </summary>
              <pre className="px-3 py-2.5 text-[11px] text-on-surface-variant font-mono whitespace-pre-wrap max-h-48 overflow-y-auto bg-surface-container/50">
                {compileLogs}
              </pre>
            </details>
          )}

          {/* 已有 .tex 但编译失败时提示可手动修复 */}
          {status === "error" && result?.tex_path && (
            <div className="space-y-2 border-t border-outline-variant/15 pt-3">
              <p className="text-[12px] text-on-surface-variant">
                .tex 文件已保存，可在本地 LaTeX 编辑器中手动修复后重新编译：
              </p>
              <button
                onClick={() => shellOpen(result.tex_path)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-outline-variant/30 text-[12px] hover:bg-surface-container transition-colors"
              >
                <FileCode2 size={12} />
                打开 .tex
              </button>
            </div>
          )}
        </div>

        {/* Footer 按钮 */}
        <div className="px-5 py-3.5 border-t border-outline-variant/15 flex justify-end gap-2">
          {status === "idle" && (
            <>
              <button
                onClick={handleCancel}
                className="px-4 py-1.5 rounded-lg text-[13px] text-on-surface-variant hover:bg-surface-container transition-colors"
              >
                取消
              </button>
              <button
                onClick={handleExport}
                disabled={!saveDir}
                className="px-4 py-1.5 rounded-lg text-[13px] bg-primary text-white hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                开始导出
              </button>
            </>
          )}
          {status === "exporting" && (
            <button
              onClick={handleCancel}
              className="px-4 py-1.5 rounded-lg text-[13px] text-on-surface-variant hover:bg-surface-container transition-colors"
            >
              取消
            </button>
          )}
          {(status === "done" || status === "error") && (
            <button
              onClick={onClose}
              className="px-4 py-1.5 rounded-lg text-[13px] bg-primary text-white hover:bg-primary/90 transition-colors"
            >
              完成
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
