import { ExternalLink } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import { installSpreadsheetClipboard } from "../../lib/spreadsheetClipboard";
import { ExternalFileCard } from "./ExternalFileCard";

// 懒加载：file-viewer 及其 office 渲染器体积较大，仅在打开文档时按需加载（REQ-83）。
const FileViewer = lazy(() => import("@file-viewer/react"));

function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

/**
 * 工作区内嵌文档预览（REQ-83）：只读渲染 pdf/docx/xlsx/pptx。
 *
 * 字节经 `readWorkspaceFileBytes` 取得（与 `readWorkspaceFile` 同一套路径校验），
 * 以 ArrayBuffer 喂给 file-viewer，避免 asset:// 跨源读取的不确定性。
 * 读取失败或渲染出错时回落到 ExternalFileCard（外部应用打开）。
 *
 * 复制（REQ-DOCCOPY）：xlsx 由 e-virt-table 以 canvas 绘制，单元格文字不在 DOM 里，
 * 浏览器原生复制拿不到内容，因此挂载时安装剪贴板桥，把框选区域接进 ⌘C；
 * 需要真正编辑时用顶部「用外部应用打开」交给系统默认应用。
 */
export function DocumentPreview() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const projectId = useFileStore((s) => s.projectId);
  const relativePath = current?.relativePath ?? "";
  const [buffer, setBuffer] = useState<ArrayBuffer | null>(null);
  const [failed, setFailed] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setBuffer(null);
    setFailed(false);
    if (!relativePath) return;
    void (async () => {
      try {
        const base64 = await api.readWorkspaceFileBytes(relativePath, projectId);
        if (!cancelled) setBuffer(base64ToArrayBuffer(base64));
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [relativePath, projectId]);

  // 表格走 canvas 渲染，DOM 里没有可复制的文字；安装桥让框选后 ⌘C 生效（REQ-DOCCOPY）。
  useEffect(() => {
    let dispose: (() => void) | null = null;
    let released = false;
    void installSpreadsheetClipboard().then((fn) => {
      if (released) fn();
      else dispose = fn;
    });
    return () => {
      released = true;
      dispose?.();
    };
  }, []);

  useEffect(() => {
    setOpenError(null);
  }, [relativePath]);

  if (!current) return null;
  if (failed) return <ExternalFileCard />;

  const loading = (
    <div className="h-full w-full flex items-center justify-center text-sm text-on-surface-variant">
      {t("workspace_fs.document_loading")}
    </div>
  );

  if (!buffer) return loading;

  return (
    <div className="h-full w-full flex flex-col">
      <div className="h-11 shrink-0 px-3 border-b border-outline-variant/20 flex items-center gap-2 bg-surface-container-low/50">
        {openError && (
          <div className="mr-auto min-w-0 truncate text-sm text-error">
            {t("workspace_fs.open_external_failed", { error: openError })}
          </div>
        )}
        <button
          type="button"
          title={t("workspace_fs.document_copy_hint")}
          className="ml-auto inline-flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/30 px-2.5 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
          onClick={async () => {
            setOpenError(null);
            try {
              await api.openVaultResource(current.relativePath, undefined, undefined, projectId);
            } catch (e) {
              setOpenError(e instanceof Error ? e.message : String(e));
            }
          }}
        >
          <ExternalLink size={14} aria-hidden="true" />
          {t("workspace_fs.open_external")}
        </button>
      </div>
      <div className="flex-1 min-h-0">
        <Suspense fallback={loading}>
          <FileViewer
            key={relativePath}
            className="h-full w-full"
            buffer={buffer}
            name={current.name}
            filename={current.name}
            options={{ toolbar: { position: "bottom-right" } }}
            onStateChange={(state) => {
              if (state.error) setFailed(true);
            }}
          />
        </Suspense>
      </div>
    </div>
  );
}
