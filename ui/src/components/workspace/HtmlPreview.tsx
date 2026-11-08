import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useMemo, useState } from "react";
import { useT } from "../../i18n";
import { assetDirectoryUrl, buildDraftDocument } from "../../lib/htmlPreview";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";

interface HtmlPreviewProps {
  /** 编辑器当前文本（含未保存草稿），与 FileWorkspace 的 draft 同源。 */
  content: string;
  relativePath: string;
}

/**
 * 预览页允许执行自身脚本与表单，但不给 allow-same-origin：
 * 文档处于独立不透明源，读不到父窗口 DOM、也拿不到宿主的 Tauri IPC。
 * 顶层导航同样未授权，页面不能把应用窗口带走。
 */
const HTML_SANDBOX = "allow-scripts allow-forms allow-modals";

/**
 * REQ-209：工作区 HTML 的应用内渲染。
 * - 已保存：iframe src 指向 resolveWorkspacePath 解析出的工作区绝对路径（asset 协议），
 *   不新增任意路径读取通道，目标始终落在当前工作区内。
 * - 有未保存草稿：走 srcdoc 渲染当前文本，并注入 base 指向同目录，尽量加载同级资源。
 */
export function HtmlPreview({ content, relativePath }: HtmlPreviewProps) {
  const t = useT();
  const projectId = useFileStore((s) => s.projectId);
  const dirty = useFileStore((s) => s.dirty);
  const name = useFileStore((s) => s.current?.name ?? relativePath);
  const [fileSrc, setFileSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    setFileSrc(null);
    setFailed(false);
    void api
      .resolveWorkspacePath(relativePath, projectId)
      .then((absolutePath) => {
        if (active) setFileSrc(convertFileSrc(absolutePath));
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [projectId, relativePath]);

  const directoryUrl = useMemo(
    () => (fileSrc ? assetDirectoryUrl(fileSrc) : null),
    [fileSrc],
  );
  const draftDocument = useMemo(
    () => buildDraftDocument(content, directoryUrl),
    [content, directoryUrl],
  );

  if (failed && !dirty) {
    return (
      <div className="h-full flex items-center justify-center text-sm text-error">
        {t("workspace_fs.html_preview_failed")}
      </div>
    );
  }

  if (!dirty && !fileSrc) {
    return (
      <div className="h-full flex items-center justify-center text-sm text-on-surface-variant">
        {t("workspace_fs.html_preview_loading")}
      </div>
    );
  }

  return (
    <div className="h-full w-full bg-white">
      <iframe
        key={dirty ? "draft" : "file"}
        title={name}
        className="h-full w-full border-0"
        sandbox={HTML_SANDBOX}
        {...(dirty ? { srcDoc: draftDocument } : { src: fileSrc ?? undefined })}
      />
    </div>
  );
}
