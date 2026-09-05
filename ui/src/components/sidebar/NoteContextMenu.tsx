import { save } from "@tauri-apps/plugin-dialog";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { convertFileSrc } from "@tauri-apps/api/core";
import { Clipboard, Download, FileCode2, FileImage, FileText, FileType2, Image, Link, Printer, Trash2 } from "lucide-react";
import { preRenderDiagramsInBody } from "../../lib/htmlExport";
import { useEffect, useRef, useState } from "react";
import { api } from "../../lib/tauri";
import { annotationToSvg, inlineSvgImages } from "../../lib/annotations";
import { withEmbeddedHandwritingFonts } from "../../lib/hwExportFonts";
import { annotationDocToPngBytes } from "../../lib/hwExportPng";
import { whenHandwritingFontsReady } from "../../lib/handwritingFonts";
import type { AnnotationDocument } from "../../types";
import { copyNoteAsMarkdown, copyNoteAsHtml } from "../../lib/clipboard";
import type { NoteContextMenuInfo } from "./types";
import { LatexExportDialog } from "../LatexExportDialog";

async function resolveAnnotationImageToDataUrl(src: string, noteId: string): Promise<string | null> {
  try {
    const absPath = await api.resolveAssetPath(src, noteId, undefined);
    const res = await fetch(convertFileSrc(absPath));
    if (!res.ok) return null;
    const buf = await res.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = "";
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    return `data:${res.headers.get("content-type") || "image/png"};base64,${btoa(binary)}`;
  } catch { return null; }
}

async function buildExportSvg(noteId: string, embedFonts = true): Promise<string | null> {
  const payload = await api.getNoteAnnotation(noteId);
  if (!payload) return null;
  const doc = JSON.parse(payload.json) as AnnotationDocument;
  let svg = annotationToSvg(doc);
  svg = await inlineSvgImages(svg, (src) => resolveAnnotationImageToDataUrl(src, noteId));
  if (embedFonts) {
    await whenHandwritingFontsReady();
    svg = await withEmbeddedHandwritingFonts(svg);
  }
  return svg;
}

async function buildExportPng(noteId: string): Promise<Uint8Array | null> {
  const payload = await api.getNoteAnnotation(noteId);
  if (!payload) return null;
  const doc = JSON.parse(payload.json) as AnnotationDocument;
  return annotationDocToPngBytes(doc, (src) => resolveAnnotationImageToDataUrl(src, noteId));
}

export function NoteContextMenu({
  info,
  onDelete,
  onClose,
  onNotify,
}: {
  info: NoteContextMenuInfo;
  onDelete: (id: string) => void;
  onClose: () => void;
  onNotify?: (ok: boolean, text: string, timeoutMs?: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [showLatexDialog, setShowLatexDialog] = useState(false);

  useEffect(() => {
    if (showLatexDialog) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("mousedown", handler);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", handler);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose, showLatexDialog]);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 2000);
  };

  const handleCopyMd = async () => {
    try {
      const note = await api.getNote(info.noteId);
      await copyNoteAsMarkdown(note.body ?? "");
      showToast("已复制为 Markdown");
    } catch {
      showToast("复制失败");
    }
    onClose();
  };

  const handleCopyHtml = async () => {
    try {
      const note = await api.getNote(info.noteId);
      await copyNoteAsHtml(note.body ?? "");
      showToast("已复制为 HTML");
    } catch {
      showToast("复制失败");
    }
    onClose();
  };

  const handleCopyRelativePath = async () => {
    try {
      await writeText(info.noteId);
      showToast("已复制相对路径");
    } catch {
      showToast("复制失败");
    }
    onClose();
  };

  const handleCopyAbsolutePath = async () => {
    try {
      const config = await api.getConfig();
      const absPath = `${config.notes_dir}/${info.noteId}`;
      await writeText(absPath);
      showToast("已复制绝对路径");
    } catch {
      showToast("复制失败");
    }
    onClose();
  };

  const handleExportMd = async () => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${info.noteTitle || "note"}.md`,
        filters: [{ name: "Markdown", extensions: ["md"] }],
      });
      if (!savePath) return;
      await api.exportNoteMd(info.noteId, savePath);
      showToast("已导出 Markdown");
    } catch {
      showToast("导出失败");
    }
  };

  const handleExportHtml = async () => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${info.noteTitle || "note"}.html`,
        filters: [{ name: "HTML 文件", extensions: ["html"] }],
      });
      if (!savePath) return;
      const note = await api.getNote(info.noteId);
      const preprocessedBody = await preRenderDiagramsInBody(
        note.body ?? "",
        note.front_matter.blocknote_content,
      );
      await api.exportNoteHtml(info.noteId, savePath, preprocessedBody);
      showToast("已导出 HTML");
    } catch {
      showToast("导出失败");
    }
  };

  const handleExportDocx = async () => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${info.noteTitle || "note"}.docx`,
        filters: [{ name: "Word 文档", extensions: ["docx"] }],
      });
      if (!savePath) return;
      const note = await api.getNote(info.noteId);
      const preprocessedBody = await preRenderDiagramsInBody(
        note.body ?? "",
        note.front_matter.blocknote_content,
        "docx",
      );
      await api.exportNoteDocx(info.noteId, savePath, preprocessedBody);
      showToast("已导出 DOCX");
    } catch {
      showToast("导出失败");
    }
  };

  const handleExportPdf = async () => {
    onClose();
    try {
      const note = await api.getNote(info.noteId);
      const preprocessedBody = await preRenderDiagramsInBody(
        note.body ?? "",
        note.front_matter.blocknote_content,
      );
      await api.openNotePrintPreview(info.noteId, preprocessedBody);
      onNotify?.(true, '已打开打印页面，点击页面上的「打印 / 保存为 PDF」继续');
    } catch {
      onNotify?.(false, "打印失败");
    }
  };

  const handleHwExportSvg = async () => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${info.noteTitle || "handwriting"}.svg`,
        filters: [{ name: "SVG 图片", extensions: ["svg"] }],
      });
      if (!savePath) return;
      const svg = await buildExportSvg(info.noteId, false);
      if (!svg) { showToast("笔记无批注数据或尚未保存"); return; }
      await api.saveBytesToFile(savePath, new TextEncoder().encode(svg));
      showToast("已导出 SVG");
    } catch {
      showToast("导出失败");
    }
  };

  const handleHwExportPng = async () => {
    onClose();
    try {
      const savePath = await save({
        defaultPath: `${info.noteTitle || "handwriting"}.png`,
        filters: [{ name: "PNG 图片", extensions: ["png"] }],
      });
      if (!savePath) return;
      const bytes = await buildExportPng(info.noteId);
      if (!bytes) { showToast("笔记无批注数据或尚未保存"); return; }
      await api.saveBytesToFile(savePath, bytes);
      showToast("已导出 PNG");
    } catch {
      showToast("导出失败");
    }
  };

  const handleHwPrint = async () => {
    onClose();
    try {
      const svg = await buildExportSvg(info.noteId);
      if (!svg) { onNotify?.(false, "笔记无批注数据"); return; }
      await api.openHwPrintHtml(info.noteId, svg);
      onNotify?.(true, "已打开打印页面，点击页面上的「打印 / 保存为 PDF」继续");
    } catch {
      onNotify?.(false, "打印失败");
    }
  };

  const isHandwriting = info.noteType === "handwriting";

  const menuItems = isHandwriting ? [
    { icon: FileImage, label: "导出为 SVG", action: handleHwExportSvg, danger: false },
    { icon: Image, label: "导出为 PNG", action: handleHwExportPng, danger: false },
    { icon: Printer, label: "打印 / 导出 PDF", action: handleHwPrint, danger: false },
    null,
    { icon: Trash2, label: "删除笔记", action: () => { onDelete(info.noteId); onClose(); }, danger: true },
  ] : [
    { icon: Clipboard, label: "复制为 Markdown", action: handleCopyMd, danger: false },
    { icon: Clipboard, label: "复制为 HTML", action: handleCopyHtml, danger: false },
    { icon: Link, label: "复制相对路径", action: handleCopyRelativePath, danger: false },
    { icon: Link, label: "复制绝对路径", action: handleCopyAbsolutePath, danger: false },
    null,
    { icon: FileText, label: "导出为 Markdown", action: handleExportMd, danger: false },
    { icon: Download, label: "导出为 HTML", action: handleExportHtml, danger: false },
    { icon: FileType2, label: "导出为 DOCX", action: handleExportDocx, danger: false },
    { icon: Printer, label: "打印 / 导出 PDF", action: handleExportPdf, danger: false },
    { icon: FileCode2, label: "导出为 LaTeX / PDF…", action: () => setShowLatexDialog(true), danger: false },
    null,
    { icon: Trash2, label: "删除笔记", action: () => { onDelete(info.noteId); onClose(); }, danger: true },
  ];

  return (
    <>
      {!showLatexDialog && (
        <div
          ref={ref}
          className="fixed z-[9999] bg-surface border border-outline-variant/20 rounded-xl shadow-xl py-1 min-w-[180px] overflow-hidden"
          style={{ top: info.y, left: info.x }}
          onContextMenu={(e) => e.preventDefault()}
        >
          {menuItems.map((item, i) =>
            item === null ? (
              <div key={`sep-${i}`} className="my-1 mx-2 border-t border-outline-variant/20" />
            ) : (
              <button
                key={item.label}
                onClick={item.action}
                className={`flex items-center gap-2.5 w-full px-3 py-2 text-left text-[13px] transition-colors ${
                  item.danger
                    ? "text-red-500 hover:bg-red-50 dark:hover:bg-red-950/30"
                    : "text-on-surface hover:bg-surface-container"
                }`}
              >
                <item.icon size={13} className="flex-shrink-0" />
                {item.label}
              </button>
            )
          )}
        </div>
      )}
      {toast && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[10000] bg-on-surface text-surface text-[12px] px-3 py-1.5 rounded-lg shadow-lg pointer-events-none">
          {toast}
        </div>
      )}
      {showLatexDialog && (
        <LatexExportDialog
          noteId={info.noteId}
          noteTitle={info.noteTitle || "note"}
          onClose={onClose}
        />
      )}
    </>
  );
}
