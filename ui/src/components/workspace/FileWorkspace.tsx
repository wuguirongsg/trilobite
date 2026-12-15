import { Code2, Eye } from "lucide-react";
import { useEffect, useState } from "react";
import { useFileStore } from "../../stores/fileStore";
import { useT } from "../../i18n";
import { isHtmlFile, isMarkdownFile } from "../../lib/fileKind";
import { FileEditor } from "./FileEditor";
import { ImagePreview } from "./ImagePreview";
import { DocumentPreview } from "./DocumentPreview";
import { ExternalFileCard } from "./ExternalFileCard";
import { VideoPreview } from "./VideoPreview";
import { HtmlPreview } from "./HtmlPreview";
import { MarkdownPreview } from "./MarkdownPreview";

export function FileWorkspace() {
  const t = useT();
  const current = useFileStore((s) => s.current);
  const openError = useFileStore((s) => s.openError);
  const saveError = useFileStore((s) => s.saveError);
  const save = useFileStore((s) => s.save);
  const draft = useFileStore((s) => s.draft);
  const [previewMode, setPreviewMode] = useState<"edit" | "preview">("preview");
  const isMarkdown = current?.kind === "text" && isMarkdownFile(current.relativePath);
  const isHtml = current?.kind === "text" && isHtmlFile(current.relativePath);
  // 可渲染预览的文本文件：Markdown 与 HTML（REQ-209），默认进预览。
  const isRenderable = isMarkdown || isHtml;
  const editLabel = isHtml ? t("workspace_fs.html_edit") : t("workspace_fs.markdown_edit");
  const previewLabel = isHtml
    ? t("workspace_fs.html_preview")
    : t("workspace_fs.markdown_preview");

  useEffect(() => {
    setPreviewMode("preview");
  }, [current?.relativePath]);

  return (
    <div className="relative h-full w-full bg-code-matrix bg-surface">
      {openError && (
        <div className="absolute top-3 left-3 z-10 text-sm text-error">{openError}</div>
      )}
      {saveError && !isRenderable && (
        <button
          type="button"
          className="absolute top-3 right-3 z-10 text-sm text-error underline"
          onClick={() => void save()}
        >
          {t("workspace_fs.save_failed")}
        </button>
      )}
      {!current && !openError && (
        <div className="h-full flex items-center justify-center text-sm text-on-surface-variant">
          {t("workspace_fs.empty")}
        </div>
      )}
      {current?.kind === "text" && !isRenderable && <FileEditor />}
      {isRenderable && current && (
        <div className="h-full flex flex-col">
          <div className="h-11 shrink-0 px-3 border-b border-outline-variant/20 flex items-center justify-end gap-1 bg-surface-container-low/50">
            {saveError && (
              <button
                type="button"
                className="mr-2 text-sm text-error underline"
                onClick={() => void save()}
              >
                {t("workspace_fs.save_failed")}
              </button>
            )}
            <div className="inline-flex rounded-md border border-outline-variant/30 p-0.5" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={previewMode === "edit"}
                title={editLabel}
                className={`p-1.5 rounded ${previewMode === "edit" ? "bg-primary text-on-primary" : "text-on-surface-variant hover:bg-surface-container"}`}
                onClick={() => setPreviewMode("edit")}
              >
                <Code2 size={16} aria-hidden="true" />
                <span className="sr-only">{editLabel}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={previewMode === "preview"}
                title={previewLabel}
                className={`p-1.5 rounded ${previewMode === "preview" ? "bg-primary text-on-primary" : "text-on-surface-variant hover:bg-surface-container"}`}
                onClick={() => setPreviewMode("preview")}
              >
                <Eye size={16} aria-hidden="true" />
                <span className="sr-only">{previewLabel}</span>
              </button>
            </div>
          </div>
          <div className="flex-1 min-h-0">
            {previewMode === "edit" ? (
              <FileEditor />
            ) : isHtml ? (
              <HtmlPreview content={draft} relativePath={current.relativePath} />
            ) : (
              <MarkdownPreview content={draft} relativePath={current.relativePath} />
            )}
          </div>
        </div>
      )}
      {current?.kind === "image" && <ImagePreview />}
      {current?.kind === "video" && <VideoPreview />}
      {current?.kind === "document" && <DocumentPreview />}
      {current?.kind === "external" && <ExternalFileCard />}
    </div>
  );
}
