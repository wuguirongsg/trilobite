import { lazy, Suspense, useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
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
 */
export function DocumentPreview() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const projectId = useFileStore((s) => s.projectId);
  const relativePath = current?.relativePath ?? "";
  const [buffer, setBuffer] = useState<ArrayBuffer | null>(null);
  const [failed, setFailed] = useState(false);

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

  if (!current) return null;
  if (failed) return <ExternalFileCard />;

  const loading = (
    <div className="h-full w-full flex items-center justify-center text-sm text-on-surface-variant">
      {t("workspace_fs.document_loading")}
    </div>
  );

  if (!buffer) return loading;

  return (
    <div className="h-full w-full">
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
  );
}
