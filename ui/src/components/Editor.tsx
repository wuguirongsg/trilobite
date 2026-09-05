import "@blocknote/core/fonts/inter.css";
import "@blocknote/mantine/style.css";
import { type Block } from "@blocknote/core";
import { en, zh } from "@blocknote/core/locales";
import { markdownExtensions } from "../lib/markdownExtensions";
import { imeCompositionExtension, isImeCompositionActiveOrRecent } from "../lib/imeCompositionExtension";
import { agentMarkdownToBlocks } from "../lib/agentMarkdownToBlocks";
import { hydrateInlineMathInBlocks } from "../lib/hydrateInlineMath";
import { blocksToMarkdownWithCustom } from "../lib/editorMarkdown";
import { noteBlockSchema } from "../lib/noteBlockSchema";
import {
  annotationToSvg,
  createAnnotationId,
  hashAnnotationContent,
} from "../lib/annotations";
import {
  type AssetBlock,
  hydrateAssetBlocks,
  prepareAssetBlocksForStorage,
  uploadNoteAsset,
} from "../lib/noteAssets";
import { BlockNoteView } from "@blocknote/mantine";
import { NoteEditorBoundary } from "../lib/blocks/BlockErrorBoundary";
import {
  useCreateBlockNote,
  SuggestionMenuController,
  LinkToolbarController,
  FormattingToolbarController,
  getDefaultReactSlashMenuItems,
} from "@blocknote/react";
import { AlertCircle, Check, Clipboard, ExternalLink, FileText, FolderOpen, Loader2, Lock, MessageSquare, MoreVertical, Palette, PanelRightOpen, PenLine, Save, X, ZoomIn } from "lucide-react";
import { open as shellOpen } from "@tauri-apps/plugin-shell";
import { CSSProperties, lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { copyEditorAsMarkdown, copyEditorAsHtml } from "../lib/clipboard";
import { turndownService } from "../lib/turndownService";
import { useNoteStore } from "../stores/noteStore";
import type { NoteColor, PaperStyle } from "../types";
import type { AnnotationDocument } from "../types";
import { api } from "../lib/tauri";
import { useEditorRefStore } from "../stores/editorRefStore";
import { useEditorDisplayStore } from "../stores/editorDisplayStore";
import { useThemeStore } from "../stores/themeStore";
import { useTypographyStore } from "../stores/typographyStore";
import { useUiStore } from "../stores/uiStore";
import { useI18n, useLocale, useT } from "../i18n";
import InPageSearch from "./InPageSearch";
import NoteGitHistoryPanel from "./NoteGitHistoryPanel";
import PageAnnotationHost, { prefetchPageAnnotationEditor } from "./annotation/PageAnnotationHost";
import EncryptionDialog from "./EncryptionDialog";
import WorkspaceHome from "./WorkspaceHome";
import { looksLikeMarkdown, hasSemanticHtml, hasHtmlTable } from "../lib/markdownDetect";
import { pasteMarkdownAtSelection } from "../lib/richTextPaste";
import {
  countChars,
  getInlineBlockText,
  isShortLatinImeArtifact,
  hasCjkText,
  isInlineTextBlock,
} from "../lib/blockText";
import { getTypographyVariables } from "../lib/typographyVars";
import { isEditorSessionCurrent, type EditorSessionIdentity } from "../lib/editorSession";
import { NOTE_COLORS, PAPER_OPTIONS, getPaperBg } from "./editor/paperStyles";
import { usePageBoundaries } from "./editor/usePageBoundaries";
import { useInPageSearch } from "./editor/useInPageSearch";
import { buildCustomSlashItems } from "./editor/slashMenuItems";
import {
  isCustomItem,
  isHeadingSubmenuItem,
  isMediaItem,
} from "./editor/slashMenuClassify";
import { attachShortcuts } from "./editor/slashShortcuts";
import { InkNoteLinkToolbar } from "./editor/InkNoteLinkToolbar";
import { CustomSlashMenu } from "./editor/CustomSlashMenu";
import { ReferencePanel } from "./editor/ReferencePanel";
import { InkNoteFormattingToolbar } from "./editor/InkNoteFormattingToolbar";
import { WikiLinkMenu, type WikiLinkSuggestion } from "./editor/WikiLinkMenu";
import { hydrateWikiLinksInBlocks, wikiLinkHref } from "../lib/wikiLinks";
import { AutoSaveScheduler } from "../lib/autosave";
import { createSaveMutex } from "../lib/saveMutex";

const HandwritingLayerLazy = lazy(() => import("./annotation/HandwritingLayer"));



export default function Editor() {
  const t = useT();
  const {
    currentNote,
    activeNoteTabId,
    draftFolder,
    notes,
    saveStatus,
    saveError,
    saveNote,
    setCurrentNote,
    markUnsaved,
    workspaceHomeVisible,
    openNote,
    editorLoadVersion,
  } = useNoteStore(useShallow((state) => ({
    currentNote: state.currentNote,
    activeNoteTabId: state.activeNoteTabId,
    draftFolder: state.draftFolder,
    notes: state.notes,
    saveStatus: state.saveStatus,
    saveError: state.saveError,
    saveNote: state.saveNote,
    setCurrentNote: state.setCurrentNote,
    markUnsaved: state.markUnsaved,
    workspaceHomeVisible: state.workspaceHomeVisible,
    openNote: state.openNote,
    editorLoadVersion: state.editorLoadVersion,
  })));
  const { setEditor, setScrollContainer, setContentArea, incrementChangeCount, setFlushActiveDraft } =
    useEditorRefStore(useShallow((state) => ({
      setEditor: state.setEditor,
      setScrollContainer: state.setScrollContainer,
      setContentArea: state.setContentArea,
      incrementChangeCount: state.incrementChangeCount,
      setFlushActiveDraft: state.setFlushActiveDraft,
    })));
  const { resolvedTheme, layoutStyle, showLineNumbers } = useThemeStore(useShallow((state) => ({
    resolvedTheme: state.resolved,
    layoutStyle: state.layoutStyle,
    showLineNumbers: state.showLineNumbers,
  })));
  const colorEinkMode = useEditorDisplayStore((state) => state.mode === "color-eink");
  const typographyConfig = useTypographyStore((state) => state.config);
  const {
    closeEncryptionDialog,
    encryptionDialogMode,
    openEncryptionDialog,
  } = useUiStore(useShallow((state) => ({
    closeEncryptionDialog: state.closeEncryptionDialog,
    encryptionDialogMode: state.encryptionDialogMode,
    openEncryptionDialog: state.openEncryptionDialog,
  })));

  const [showWritingComments, setShowWritingComments] = useState(true);

  const [title, setTitle] = useState("");
  const [color, setColor] = useState<NoteColor | undefined>(undefined);
  const [paper, setPaper] = useState<PaperStyle | undefined>(undefined);
  const [pageMode, setPageMode] = useState<"single" | "multi" | undefined>(undefined);
  const editorWrapperRef = useRef<HTMLDivElement>(null);
  const { pageBoundaries, scheduleMeasure: schedulePageBoundaryMeasure } = usePageBoundaries(pageMode, editorWrapperRef);
  const [showColorPicker, setShowColorPicker] = useState(false);
  const [showPaperPicker, setShowPaperPicker] = useState(false);
  const [tags, setTags] = useState<string[]>([]);
  const [newTag, setNewTag] = useState("");
  const [charCount, setCharCount] = useState(0);
  const [annotationActive, setAnnotationActive] = useState(false);
  const [annotationVisible, setAnnotationVisible] = useState(true);
  const [copyMenuOpen, setCopyMenuOpen] = useState(false);
  const [copyToast, setCopyToast] = useState<string | null>(null);
  const [referencePanelOpen, setReferencePanelOpen] = useState(false);
  const [pendingKbReference, setPendingKbReference] = useState<{ bookId: string; path: string } | null>(null);
  const copyMenuRef = useRef<HTMLDivElement>(null);
  const [annotationDoc, setAnnotationDoc] = useState<AnnotationDocument | null>(null);
  const [annotationContentHash, setAnnotationContentHash] = useState("");
  const [annotationError, setAnnotationError] = useState("");
  const [annotationLoading, setAnnotationLoading] = useState(false);
  const [hwZoom, setHwZoom] = useState(1);
  const [editorZoom, setEditorZoom] = useState<"small" | "medium" | "large">(() => {
    if (typeof localStorage === "undefined") return "medium";
    const stored = localStorage.getItem("inknote:editor-zoom");
    if (stored === "small" || stored === "medium" || stored === "large") return stored;
    return "medium";
  });

  const handleZoomChange = (zoom: "small" | "medium" | "large") => {
    setEditorZoom(zoom);
    if (typeof localStorage !== "undefined") {
      localStorage.setItem("inknote:editor-zoom", zoom);
    }
  };

  const titleRef = useRef<HTMLTextAreaElement>(null);
  const bodyRef = useRef("");
  const assetUrlsRef = useRef(new Map<string, string>());
  const assetContextRef = useRef({ noteId: "", draftFolder: "" });
  // 分段加载：超过此行数时只装载第一段，剩余存入 ref，保存时自动合并
  const LARGE_FILE_LINE_THRESHOLD = 3000;
  const LARGE_FILE_CHUNK_LINES = 1000;
  const remainingLargeBodyRef = useRef(""); // 未装入编辑器的剩余行（原始 Markdown）
  const [largeTotalLines, setLargeTotalLines] = useState(0);
  const [largeLoadedLines, setLargeLoadedLines] = useState(0);
  const [isLoadingMoreChunk, setIsLoadingMoreChunk] = useState(false);
  const [readyLoadVersion, setReadyLoadVersion] = useState(-1);
  const isLoadingRef = useRef(false);
  const loadIdRef = useRef(0);
  const autoSaveSchedulerRef = useRef(new AutoSaveScheduler());
  const charCountTimerRef = useRef<ReturnType<typeof setTimeout>>();
  const annotationSaveTimerRef = useRef<ReturnType<typeof setTimeout>>();
  const pendingAnnotationSaveRef = useRef<AnnotationDocument | null>(null);
  const currentNoteRef = useRef(currentNote);
  const annotationDirtyRef = useRef(false);
  // 最后一次加载/保存的内容快照。BlockNote 的 replaceBlocks 及其延迟副作用也会触发
  // onChange；只有快照实际变化时才允许自动保存，不能让“打开笔记”写回文件。
  const savedEditorSnapshotRef = useRef<string | null>(null);

  useEffect(() => {
    if (!copyMenuOpen) return;
    const handler = (e: MouseEvent) => {
      if (copyMenuRef.current && !copyMenuRef.current.contains(e.target as Node)) {
        setCopyMenuOpen(false);
        setShowColorPicker(false);
        setShowPaperPicker(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [copyMenuOpen]);

  useEffect(() => {
    currentNoteRef.current = currentNote;
  }, [currentNote]);

  // 监听 VideoBlock 上传完成后派发的事件，把 previewUrl→relativePath 映射写入 assetUrlsRef
  useEffect(() => {
    const handler = (e: Event) => {
      const { previewUrl, relativePath } = (e as CustomEvent<{ previewUrl: string; relativePath: string }>).detail;
      if (previewUrl && relativePath) {
        assetUrlsRef.current.set(previewUrl, relativePath);
      }
    };
    window.addEventListener("inknote:video-asset-registered", handler);
    return () => window.removeEventListener("inknote:video-asset-registered", handler);
  }, []);

  // 写作注释显示/隐藏：仅当前笔记会话有效，切换笔记后恢复默认展示
  useEffect(() => {
    setShowWritingComments(true);
  }, [currentNote?.id]);

  const showCopyToast = (msg: string) => {
    setCopyToast(msg);
    setTimeout(() => setCopyToast(null), 2000);
  };

  const handleCopyMd = async () => {
    try { await copyEditorAsMarkdown(editor); showCopyToast("已复制为 Markdown"); }
    catch { showCopyToast("复制失败"); }
    setCopyMenuOpen(false);
    setShowColorPicker(false);
    setShowPaperPicker(false);
  };

  const handleCopyHtml = async () => {
    try { await copyEditorAsHtml(editor); showCopyToast("已复制为 HTML"); }
    catch { showCopyToast("复制失败"); }
    setCopyMenuOpen(false);
    setShowColorPicker(false);
    setShowPaperPicker(false);
  };
  const handleSaveRef = useRef<(options?: { force?: boolean }) => Promise<void>>();
  // handleSave 的多个触发入口（防抖定时器/最长等待/Cmd+S/导航冲刷/颜色标签变更）
  // 可能几乎同时发生；直接并发调用会对同一个空 noteId 并发发起 saveNote，
  // 产生两篇"无标题"笔记。runSaveRef 经 createSaveMutex 包装，保存进行中时
  // 新触发只排队一次收尾重跑（重跑会重新读取 handleSaveRef.current，拿到
  // 当时最新的编辑器状态），不并发发起第二次保存。
  const runSaveRef = useRef(
    createSaveMutex((options) => handleSaveRef.current?.(options) ?? Promise.resolve()),
  );
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const contentAreaRef = useRef<HTMLDivElement>(null);
  const {
    inPageSearchOpen,
    inPageTerm,
    setInPageTerm,
    matchCount,
    currentMatchIdx,
    closeInPageSearch,
    goToMatch,
  } = useInPageSearch(contentAreaRef, currentNote?.id);

  const appLocale = useLocale();
  const blockNoteDictionary = appLocale === "zh-CN" ? zh : en;

  const editor = useCreateBlockNote({
    schema: noteBlockSchema,
    extensions: [imeCompositionExtension, ...markdownExtensions],
    dictionary: blockNoteDictionary,
    uploadFile: (file) =>
      uploadNoteAsset(
        file,
        assetUrlsRef.current,
        assetContextRef.current.noteId || undefined,
        assetContextRef.current.draftFolder || undefined,
      ),
    pasteHandler: ({ event, editor: ed, defaultPasteHandler }) => {
      const imageFiles = Array.from(event.clipboardData?.items ?? [])
        .filter(
          (item) => item.kind === "file" && item.type.startsWith("image/"),
        )
        .map((item) => item.getAsFile())
        .filter((file): file is File => file !== null);
      if (imageFiles.length > 0) {
        void (async () => {
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          const imageEditor = ed as any;
          let referenceBlock = imageEditor.getTextCursorPosition().block;

          for (const [index, file] of imageFiles.entries()) {
            const name = file.name || `screenshot-${index + 1}.png`;
            const isEmpty =
              referenceBlock.type === "paragraph" &&
              Array.isArray(referenceBlock.content) &&
              referenceBlock.content.length === 0;
            const imageBlock = isEmpty
              ? imageEditor.updateBlock(referenceBlock, {
                  type: "image",
                  props: { name },
                })
              : imageEditor.insertBlocks(
                  [{ type: "image", props: { name } }],
                  referenceBlock,
                  "after",
                )[0];

            try {
              const update = await uploadNoteAsset(
                file,
                assetUrlsRef.current,
                assetContextRef.current.noteId || undefined,
                assetContextRef.current.draftFolder || undefined,
              );
              referenceBlock = imageEditor.updateBlock(imageBlock, update);
            } catch (error) {
              imageEditor.removeBlocks([imageBlock]);
              console.error("paste image failed:", error);
            }
          }
        })();
        return true;
      }

      const plain = event.clipboardData?.getData("text/plain") ?? "";
      const html = event.clipboardData?.getData("text/html");

      // 纯文本（无 HTML）：直接交给 BlockNote 默认处理器
      // defaultPasteHandler 内置 plainTextAsMarkdown=true，会正确解析 Markdown 语法
      if (!html) return defaultPasteHandler();

      // 表格交给 BlockNote 原生 HTML paste；Markdown 转换会把 table 降级成普通段落。
      if (hasHtmlTable(html)) {
        return defaultPasteHandler({ prioritizeMarkdownOverHTML: false });
      }

      let md: string;
      if (looksLikeMarkdown(plain) && !hasSemanticHtml(html)) {
        md = plain;
      } else {
        try {
          md = turndownService.turndown(html);
        } catch {
          md = plain;
        }
      }

      if (!md.trim()) return defaultPasteHandler();

      // pasteMarkdown 通过 ProseMirror 事务写入，保留并替换当前 selection。
      // 不要先转换为 blocks 后再 insertBlocks(..., "after")，那会忽略块内光标
      // 和跨块选区，导致内容总是落在当前块的下一行。
      pasteMarkdownAtSelection(ed, md);
      return true;
    },
  });
  const editorContainerRef = useRef<HTMLDivElement>(null);
  assetContextRef.current = {
    noteId: currentNote?.id ?? "",
    draftFolder,
  };

  const computeAnnotationHash = useCallback(async () => {
    const storedBlocks = prepareAssetBlocksForStorage(
      editor.document as AssetBlock[],
      assetUrlsRef.current,
    );
    return hashAnnotationContent(storedBlocks);
  }, [editor]);

  // 注册 editor 和 DOM refs 到 editorRefStore，供 RightPanel 使用
  useEffect(() => {
    setEditor(editor);
    return () => setEditor(null);
  }, [editor, setEditor]);

  useEffect(() => {
    const el = titleRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [title]);

  useEffect(() => {
    if (scrollContainerRef.current) setScrollContainer(scrollContainerRef.current);
    if (contentAreaRef.current) setContentArea(contentAreaRef.current);
    return () => {
      setScrollContainer(null);
      setContentArea(null);
    };
  }, [setScrollContainer, setContentArea, currentNote?.id]);

  // Editor 组件卸载时（例如切到设置/Agent 等非 workspace 视图）使 loadId 失效，
  // 防止仍在进行中的异步加载（图片 hydrate、markdown 解析、双 rAF 调度）在组件卸载后
  // 才 resolve，继续对已销毁的 editor 实例调用 replaceBlocks，
  // 导致 "Blocks with the following IDs could not be found in the editor" /
  // "Block doesn't have id" 报错。
  useEffect(() => {
    return () => {
      loadIdRef.current += 1;
    };
  }, []);

  // 切换笔记时加载内容，loadId 守卫防止竞态
  useEffect(() => {
    isLoadingRef.current = true;
    savedEditorSnapshotRef.current = null;
    clearTimeout(charCountTimerRef.current);
    scrollContainerRef.current?.scrollTo({ top: 0 });
    const loadId = ++loadIdRef.current;
    console.debug("[autosave] 加载 effect 启动", { loadId, noteId: currentNote?.id, editorLoadVersion });

    // 切换笔记时重置分段状态
    remainingLargeBodyRef.current = "";
    setLargeTotalLines(0);
    setLargeLoadedLines(0);

    // 兜底：图片/资源 hydrate 或 IPC 调用极少数情况下会一直不 resolve，导致
    // readyLoadVersion 永远追不上 editorLoadVersion——handleSave 的 ready 门禁
    // （见下方 handleSave）会永久拦住自动保存，表现为"无论编辑多少、等多久都
    // 是未保存"。超时后强制放行门禁，代价至多是一次迟到的 replaceBlocks 竞态，
    // 好于用户编辑内容彻底保存不了。
    const readyGateTimeoutId = setTimeout(() => {
      if (loadId !== loadIdRef.current) return;
      console.error("笔记内容加载超时，强制解除自动保存 ready 门禁", currentNote?.id);
      isLoadingRef.current = false;
      setReadyLoadVersion(editorLoadVersion);
    }, 8_000);

    if (currentNote?.front_matter.note_type === "handwriting") {
      // 手写笔记不需要加载 BlockNote 内容，只更新元数据状态并直接返回，避免在未挂载的 editor 上调用 replaceBlocks
      setTitle(currentNote.front_matter.title);
      setColor(currentNote.front_matter.color ?? undefined);
      setPaper(currentNote.front_matter.paper ?? undefined);
      setPageMode(currentNote.front_matter.page_mode ?? undefined);
      setTags(currentNote.front_matter.tags ?? []);
      isLoadingRef.current = false;
      setReadyLoadVersion(editorLoadVersion);
      clearTimeout(readyGateTimeoutId);
      return;
    }

    const finishLoad = () => {
      if (loadId !== loadIdRef.current) {
        console.debug("[autosave] finishLoad 放弹：loadId 已过期", { loadId, current: loadIdRef.current });
        return;
      }
      clearTimeout(readyGateTimeoutId);
      isLoadingRef.current = false;
      setReadyLoadVersion(editorLoadVersion);
      console.debug("[autosave] finishLoad：ready 门禁已放行", { loadId, editorLoadVersion });
    };

    // 双 rAF 确保 BlockNote 完成 DOM 渲染后再结束加载状态
    const finishLoadAfterRender = () => {
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (loadId !== loadIdRef.current) return;
        finishLoad();
        incrementChangeCount();
      }));
    };

    const failLoad = (error: unknown) => {
      if (loadId !== loadIdRef.current) return;
      console.error("load note failed:", error);
      finishLoad();
    };

    // 单 rAF 将 replaceBlocks 延到下一帧，避免阻塞点击响应。
    // 同时在同一帧内更新 title/color/paper/pageMode/tags，避免标题先于内容切换造成错位闪烁。
    const scheduleReplaceBlocks = (blocks: Parameters<typeof editor.replaceBlocks>[1]) => {
      requestAnimationFrame(() => {
        if (loadId !== loadIdRef.current) return;
        if (currentNote) {
          setTitle(currentNote.front_matter.title);
          setColor(currentNote.front_matter.color ?? undefined);
          setPaper(currentNote.front_matter.paper ?? undefined);
          setPageMode(currentNote.front_matter.page_mode ?? undefined);
          setTags(currentNote.front_matter.tags ?? []);
        } else {
          setTitle("");
          setColor(undefined);
          setPaper(undefined);
          setPageMode(undefined);
          setTags([]);
        }
        editor.replaceBlocks(editor.document, blocks);
        const loadedBlocks = prepareAssetBlocksForStorage(
          editor.document as AssetBlock[],
          assetUrlsRef.current,
        );
        savedEditorSnapshotRef.current = JSON.stringify({
          blocks: loadedBlocks,
          title: currentNote?.front_matter.title ?? "",
          color: currentNote?.front_matter.color,
          paper: currentNote?.front_matter.paper,
          pageMode: currentNote?.front_matter.page_mode,
          tags: currentNote?.front_matter.tags ?? [],
        });
        finishLoadAfterRender();
      });
    };

    if (!currentNote) {
      assetUrlsRef.current.clear();
      setCharCount(0);
      bodyRef.current = "";
      const blocks = editor.tryParseMarkdownToBlocks("");
      Promise.resolve(blocks).then((b) => {
        if (loadId !== loadIdRef.current) return;
        scheduleReplaceBlocks(Array.isArray(b) ? b : []);
      }).catch(failLoad);
      return;
    }

    assetUrlsRef.current.clear();

    // 判断是否为大文件，决定本次装载哪一段
    const bodyLines = currentNote.body.split("\n");
    const isLargeFileLoad = bodyLines.length > LARGE_FILE_LINE_THRESHOLD;
    let bodyToLoad = currentNote.body;

    if (isLargeFileLoad) {
      bodyToLoad = bodyLines.slice(0, LARGE_FILE_CHUNK_LINES).join("\n");
      remainingLargeBodyRef.current = bodyLines.slice(LARGE_FILE_CHUNK_LINES).join("\n");
      setLargeTotalLines(bodyLines.length);
      setLargeLoadedLines(LARGE_FILE_CHUNK_LINES);
    }

    bodyRef.current = bodyToLoad;
    setCharCount(countChars(bodyToLoad));

    const applyHydrated = async (rawBlocks: AssetBlock[]) => {
      let finalBlocks: Parameters<typeof editor.replaceBlocks>[1];
      try {
        finalBlocks = await hydrateAssetBlocks(
          hydrateInlineMathInBlocks(rawBlocks),
          assetUrlsRef.current,
          currentNote.id || undefined,
          draftFolder || undefined,
        ) as Parameters<typeof editor.replaceBlocks>[1];
      } catch {
        if (loadId !== loadIdRef.current) return;
        try {
          const fallback = await Promise.resolve(editor.tryParseMarkdownToBlocks(bodyToLoad));
          finalBlocks = (Array.isArray(fallback) ? fallback : []) as Parameters<typeof editor.replaceBlocks>[1];
        } catch (error) {
          failLoad(error);
          return;
        }
      }
      if (loadId !== loadIdRef.current) return;
      scheduleReplaceBlocks(finalBlocks);
    };

    // 大文件时跳过 blocknote_content 缓存（缓存仅含首段，下次打开会丢失剩余内容）
    const saved = isLargeFileLoad ? null : currentNote.front_matter.blocknote_content;
    if (saved) {
      try {
        const blocks = hydrateWikiLinksInBlocks(JSON.parse(saved) as AssetBlock[]);
        applyHydrated(blocks);
      } catch {
        agentMarkdownToBlocks(editor, bodyToLoad).then((b) => {
          if (loadId !== loadIdRef.current) return;
          applyHydrated((Array.isArray(b) ? b : []) as AssetBlock[]);
        }).catch(failLoad);
      }
    } else {
      agentMarkdownToBlocks(editor, bodyToLoad).then((b) => {
        if (loadId !== loadIdRef.current) return;
        applyHydrated((Array.isArray(b) ? b : []) as AssetBlock[]);
      }).catch(failLoad);
    }
  }, [editorLoadVersion, currentNote?.is_locked]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setAnnotationActive(false);
    setAnnotationVisible(true);
    setAnnotationError("");
    setAnnotationDoc(null);
    setAnnotationContentHash("");
    setAnnotationLoading(Boolean(currentNote?.id && currentNote.front_matter.annotation && !currentNote.is_locked));
    annotationDirtyRef.current = false;
    clearTimeout(annotationSaveTimerRef.current);

    if (!currentNote?.id || currentNote.is_locked) {
      setAnnotationLoading(false);
      return;
    }
    const loadId = loadIdRef.current;
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const [contentHash, payload] = await Promise.all([
            computeAnnotationHash(),
            api.getNoteAnnotation(currentNote.id),
          ]);
          if (loadId !== loadIdRef.current) return;
          setAnnotationContentHash(contentHash);
          if (!payload) {
            setAnnotationLoading(false);
            return;
          }
          const parsed = JSON.parse(payload.json) as AnnotationDocument;
          if (!annotationDirtyRef.current) {
            setAnnotationDoc(parsed);
          }
          setAnnotationVisible(payload.annotation.status === "valid");
        } catch (error) {
          if (loadId !== loadIdRef.current) return;
          console.error("load annotation failed:", error);
          setAnnotationError("批注加载失败");
        } finally {
          if (loadId === loadIdRef.current) {
            setAnnotationLoading(false);
          }
        }
      })();
    }, 250);
    return () => clearTimeout(timer);
  }, [computeAnnotationHash, currentNote?.id, currentNote?.is_locked]);

  // 手写笔记：切换到该笔记时自动激活批注层（在批注重置 effect 之后运行）
  useEffect(() => {
    if (currentNote?.front_matter.note_type === "handwriting") {
      setAnnotationActive(true);
      setAnnotationVisible(true);
    }
  }, [currentNote?.id, currentNote?.front_matter.note_type]);

  // 加载下一段内容到编辑器末尾
  const handleLoadMoreChunk = useCallback(async () => {
    if (!remainingLargeBodyRef.current || isLoadingMoreChunk) return;
    setIsLoadingMoreChunk(true);
    isLoadingRef.current = true; // 防止 insertBlocks 触发的 onChange 发起自动保存

    const lines = remainingLargeBodyRef.current.split("\n");
    const nextLines = lines.slice(0, LARGE_FILE_CHUNK_LINES);
    remainingLargeBodyRef.current = lines.slice(LARGE_FILE_CHUNK_LINES).join("\n");
    setLargeLoadedLines((prev) => prev + nextLines.length);

    const newBlocks = await agentMarkdownToBlocks(editor, nextLines.join("\n"));
    const lastBlock = editor.document[editor.document.length - 1];
    if (lastBlock && newBlocks.length > 0) {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      editor.insertBlocks(newBlocks as any, lastBlock, "after");
    }

    isLoadingRef.current = false;
    setIsLoadingMoreChunk(false);
  }, [editor, isLoadingMoreChunk]);

  const handleSave = useCallback(async ({ force = false }: { force?: boolean } = {}) => {
    // 加密笔记未解锁时不保存（防止明文覆盖密文）
    const currentNoteId = currentNote?.id ?? "";
    const activeTabPointsElsewhere = Boolean(
      currentNoteId &&
      activeNoteTabId &&
      activeNoteTabId !== currentNoteId,
    );
    if (currentNote?.is_locked) {
      console.debug("[autosave] 跳过：笔记已加密未解锁", { currentNoteId });
      return;
    }
    if (!force && activeTabPointsElsewhere) {
      console.debug("[autosave] 跳过：activeNoteTabId 指向别的标签", { activeNoteTabId, currentNoteId });
      return;
    }
    if (isLoadingRef.current) {
      console.debug("[autosave] 跳过：isLoadingRef 仍为 true（内容还在装载）", { currentNoteId });
      return;
    }
    if (readyLoadVersion !== editorLoadVersion) {
      console.debug("[autosave] 跳过：ready 门禁未放行", { readyLoadVersion, editorLoadVersion, currentNoteId });
      return;
    }
    const saveSession: EditorSessionIdentity = {
      noteId: currentNoteId,
      tabId: activeNoteTabId,
      loadVersion: editorLoadVersion,
    };
    const storedBlocks = prepareAssetBlocksForStorage(
      editor.document as AssetBlock[],
      assetUrlsRef.current,
    );
    const saveSnapshot = JSON.stringify({
      blocks: storedBlocks,
      title,
      color,
      paper,
      pageMode,
      tags,
    });
    // 加载时的程序化 replaceBlocks 也可能异步发出 onChange。若编辑器状态并未
    // 改变，不向后端发送 save_note；后端保存会更新文件 mtime / updated_at。
    if (saveSnapshot === savedEditorSnapshotRef.current) {
      console.debug("[autosave] 跳过：内容快照与上次保存/加载时一致，视为无变化", { currentNoteId });
      return;
    }
    console.debug("[autosave] 通过所有门禁，开始序列化并调用 saveNote", { currentNoteId, force });
    const editorBody = await blocksToMarkdownWithCustom(
      editor,
      storedBlocks as Block[],
    );
    // 分段加载时：追加未装入编辑器的剩余内容，确保完整文件不丢失
    const body = remainingLargeBodyRef.current
      ? editorBody.trimEnd() + "\n\n" + remainingLargeBodyRef.current
      : editorBody;

    const contentHash = await hashAnnotationContent(storedBlocks);
    setAnnotationContentHash(contentHash);
    const currentAnnotation = currentNote?.front_matter.annotation;
    const annotation = currentAnnotation;
    // 分段模式时不缓存 blocknote_content（缓存仅含首段，下次打开会漏掉剩余内容）
    const blocknote_content = remainingLargeBodyRef.current
      ? undefined
      : JSON.stringify(storedBlocks);
    const fm = {
      ...(currentNote?.front_matter ?? {
        source_type: "manual" as const,
        auto_generated: false,
      }),
      title,
      color,
      paper,
      tags,
      blocknote_content,
      annotation,
    };
    const latest = useNoteStore.getState();
    if (!force && !isEditorSessionCurrent(saveSession, {
      noteId: latest.currentNote?.id ?? "",
      tabId: latest.activeNoteTabId,
      loadVersion: latest.editorLoadVersion,
    })) {
      console.debug("[autosave] 跳过：序列化耗时期间会话已切换，isEditorSessionCurrent=false", {
        saveSession,
        latestNoteId: latest.currentNote?.id,
        latestTabId: latest.activeNoteTabId,
        latestLoadVersion: latest.editorLoadVersion,
      });
      return;
    }
    console.debug("[autosave] 调用 saveNote", { noteId: saveSession.noteId, tabId: saveSession.tabId });
    await saveNote(fm, body, {
      noteId: saveSession.noteId,
      tabId: saveSession.tabId,
      draftFolder,
    });
    console.debug("[autosave] saveNote 已返回", { noteId: saveSession.noteId });
    const afterSave = useNoteStore.getState();
    const stillCurrent = isEditorSessionCurrent(saveSession, {
      noteId: afterSave.currentNote?.id ?? "",
      tabId: afterSave.activeNoteTabId,
      loadVersion: afterSave.editorLoadVersion,
    });
    // 新建草稿首次保存、已有笔记标题改名都会迁移 note id；只有仍停留在
    // 同一加载版本且当前文档确实完成迁移时，才更新保存快照。
    const migratedNoteId =
      (saveSession.noteId === "" || saveSession.tabId === saveSession.noteId) &&
      afterSave.editorLoadVersion === saveSession.loadVersion &&
      Boolean(afterSave.currentNote?.id) &&
      afterSave.activeNoteTabId === afterSave.currentNote?.id;
    if (stillCurrent || migratedNoteId || force) {
      savedEditorSnapshotRef.current = saveSnapshot;
    }
  }, [activeNoteTabId, currentNote, title, color, paper, pageMode, tags, editor, editorLoadVersion, readyLoadVersion, draftFolder, saveNote]);

  // 始终指向最新的 handleSave，避免定时器回调捕获过时闭包
  useEffect(() => {
    handleSaveRef.current = handleSave;
  });

  // 供 noteStore 在切换笔记/关闭标签/回工作区前调用，把待保存内容同步落盘。
  useEffect(() => {
    setFlushActiveDraft(() => autoSaveSchedulerRef.current.flush(() => runSaveRef.current?.({ force: true })));
    return () => setFlushActiveDraft(null);
  }, [setFlushActiveDraft]);

  // Cmd/Ctrl+S 保存
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        void runSaveRef.current?.();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const triggerAutoSave = () => {
    // 输入的第一个字符就把状态按钮同步成"未保存"，不等 1 秒防抖计时器触发；
    // 否则用户改动内容后按钮仍显示上一次的"已保存"，容易误以为已经落盘。
    markUnsaved();
    // 必须从 store 现读，不能用渲染作用域里的 currentNote/activeNoteTabId/
    // editorLoadVersion：triggerAutoSave 本身没有 useCallback 记忆化，但调用它
    // 的 handleEditorChange 是记忆化的，依赖数组里没有 triggerAutoSave，一旦
    // handleEditorChange 在挂载早期（currentNote 还是初始的 null）被创建后就
    // 不再重建，会永远闭包住那一刻的空 noteId/tabId，导致这里排的会话身份和
    // 保存时的真实身份永远不匹配，autosave 每次都在最后一步被会话校验拦掉。
    const liveState = useNoteStore.getState();
    const saveSession: EditorSessionIdentity = {
      noteId: liveState.currentNote?.id ?? "",
      tabId: liveState.activeNoteTabId,
      loadVersion: liveState.editorLoadVersion,
    };
    console.debug("[autosave] triggerAutoSave：已排入防抖计时器", saveSession);
    autoSaveSchedulerRef.current.schedule(function attemptSave() {
      const latest = useNoteStore.getState();
      console.debug("[autosave] 防抖计时器触发，检查会话是否仍当前", {
        saveSession,
        latestNoteId: latest.currentNote?.id,
        latestTabId: latest.activeNoteTabId,
        latestLoadVersion: latest.editorLoadVersion,
      });
      if (!isEditorSessionCurrent(saveSession, {
        noteId: latest.currentNote?.id ?? "",
        tabId: latest.activeNoteTabId,
        loadVersion: latest.editorLoadVersion,
      })) {
        console.debug("[autosave] 跳过：会话已不是触发时的那个（笔记/标签/加载版本变了）");
        return;
      }
      if (isLoadingRef.current) {
        // 笔记内容（图片 hydrate 等）仍在异步加载，防抖/最长等待计时器触发时
        // 若直接放弃，之后不会再有计时器重试，用户会一直停在"未保存"。这里
        // 短延时后重试，直到加载完成（有 8s 兜底超时，见加载 effect）。
        console.debug("[autosave] isLoadingRef 仍为 true，300ms 后重试");
        setTimeout(attemptSave, 300);
        return;
      }
      console.debug("[autosave] 调用 runSaveRef（进入 saveMutex）");
      void runSaveRef.current?.();
    });
  };

  // 切换标签或装载新文档前，把当前编辑器快照发往 Rust 单写入者。异步请求
  // 不会阻塞导航，但以 force 绕过“新标签已激活”的会话守卫，避免丢字。
  useEffect(() => {
    return () => {
      void autoSaveSchedulerRef.current.flush(() => runSaveRef.current?.({ force: true }));
    };
  }, [activeNoteTabId, editorLoadVersion]);

  useEffect(() => () => {
    void autoSaveSchedulerRef.current.flush(() => runSaveRef.current?.({ force: true }));
  }, []);

  const scheduleCharCountSync = useCallback(() => {
    clearTimeout(charCountTimerRef.current);
    const loadId = loadIdRef.current;
    charCountTimerRef.current = setTimeout(() => {
      void (async () => {
        try {
          const markdown = await editor.blocksToMarkdownLossy(editor.document);
          if (loadId !== loadIdRef.current) return;
          bodyRef.current = markdown;
          setCharCount(countChars(markdown));
        } catch (error) {
          if (loadId === loadIdRef.current) {
            console.error("update character count failed:", error);
          }
        }
      })();
    }, 750);
  }, [editor]);

  useEffect(() => () => clearTimeout(charCountTimerRef.current), []);

  const persistAnnotationDocument = useCallback(async (document: AnnotationDocument) => {
    const noteId = document.note_id || currentNoteRef.current?.id;
    if (!noteId) return;
    try {
      const saved = await api.saveNoteAnnotation(
        noteId,
        document.content_hash,
        JSON.stringify(document, null, 2),
        annotationToSvg(document),
        document.annotation_id,
        "valid",
      );
      const latestNote = useNoteStore.getState().currentNote;
      if (latestNote?.id === noteId) {
        setCurrentNote({
          ...latestNote,
          front_matter: {
            ...latestNote.front_matter,
            annotation: saved,
          },
        });
        setAnnotationError("");
      }
    } catch (error) {
      console.error("save annotation failed:", error);
      if (useNoteStore.getState().currentNote?.id === noteId) {
        setAnnotationError("批注保存失败");
      }
    }
  }, [setCurrentNote]);

  const flushPendingAnnotationSave = useCallback(() => {
    const pending = pendingAnnotationSaveRef.current;
    if (!pending) return;
    clearTimeout(annotationSaveTimerRef.current);
    pendingAnnotationSaveRef.current = null;
    void persistAnnotationDocument(pending);
  }, [persistAnnotationDocument]);

  const saveAnnotationDocument = useCallback((document: AnnotationDocument, options?: { immediate?: boolean }) => {
    if (!document.note_id && !currentNoteRef.current?.id) return;
    clearTimeout(annotationSaveTimerRef.current);
    pendingAnnotationSaveRef.current = document;
    if (options?.immediate) {
      pendingAnnotationSaveRef.current = null;
      void persistAnnotationDocument(document);
      return;
    }
    annotationSaveTimerRef.current = setTimeout(() => {
      const pending = pendingAnnotationSaveRef.current;
      pendingAnnotationSaveRef.current = null;
      if (pending) void persistAnnotationDocument(pending);
    }, 800);
  }, [persistAnnotationDocument]);

  useEffect(() => {
    return () => flushPendingAnnotationSave();
  }, [currentNote?.id, flushPendingAnnotationSave]);

  const handleAnnotationDocumentChange = useCallback((document: AnnotationDocument, options?: { immediate?: boolean }) => {
    if (!currentNote?.id) {
      setAnnotationError("请先保存笔记后再批注");
      return;
    }
    const contentHash =
      annotationContentHash ||
      currentNote.front_matter.annotation?.content_hash ||
      document.content_hash;
    const next = {
      ...document,
      note_id: currentNote.id,
      annotation_id:
        document.annotation_id ||
        currentNote.front_matter.annotation?.id ||
        createAnnotationId(),
      content_hash: contentHash,
    };
    annotationDirtyRef.current = true;
    setAnnotationDoc(next);
    saveAnnotationDocument(next, options);
  }, [annotationContentHash, currentNote, saveAnnotationDocument]);

  const startAnnotationMode = useCallback(() => {
    if (!currentNote?.id) {
      setAnnotationError("请先保存笔记后再批注");
      return;
    }
    prefetchPageAnnotationEditor();
    void (async () => {
      const contentHash = await computeAnnotationHash();
      setAnnotationContentHash(contentHash);
      setAnnotationVisible(true);
      setAnnotationActive(true);
      setAnnotationError("");
    })();
  }, [computeAnnotationHash, currentNote]);

const handleClearAnnotation = useCallback(() => {
    if (!currentNote?.id) return;
    void (async () => {
      const contentHash = await computeAnnotationHash();
      const next: AnnotationDocument = {
        ...(annotationDoc ?? {
          version: 1,
          note_id: currentNote.id,
          annotation_id:
            currentNote.front_matter.annotation?.id ||
            createAnnotationId(),
          canvas: {
            coordinate_space: "editor-content",
            base_width: 1,
            content_height: 1,
          },
          strokes: [],
        }),
        note_id: currentNote.id,
        annotation_id:
          annotationDoc?.annotation_id ||
          currentNote.front_matter.annotation?.id ||
          createAnnotationId(),
        content_hash: contentHash,
        strokes: [],
      };
      setAnnotationContentHash(contentHash);
      setAnnotationActive(false);
      setAnnotationVisible(false);
      setAnnotationDoc(next);
      saveAnnotationDocument(next, { immediate: true });
    })();
  }, [annotationDoc, computeAnnotationHash, currentNote, saveAnnotationDocument]);

  const saveAfterStateUpdate = () => {
    const saveSession: EditorSessionIdentity = {
      noteId: currentNote?.id ?? "",
      tabId: activeNoteTabId,
      loadVersion: editorLoadVersion,
    };
    setTimeout(() => {
      const latest = useNoteStore.getState();
      if (!isEditorSessionCurrent(saveSession, {
        noteId: latest.currentNote?.id ?? "",
        tabId: latest.activeNoteTabId,
        loadVersion: latest.editorLoadVersion,
      })) return;
      if (isLoadingRef.current) return;
      void runSaveRef.current?.();
    }, 0);
  };

  const handleColorChange = (c: NoteColor | undefined) => {
    setColor(c);
    saveAfterStateUpdate();
  };

  const handlePaperChange = (p: PaperStyle | undefined) => {
    setPaper(p);
    saveAfterStateUpdate();
  };

  const handleAddTag = () => {
    const trimmed = newTag.trim().replace(/^#/, "");
    if (!trimmed || tags.includes(trimmed)) {
      setNewTag("");
      return;
    }
    const next = [...tags, trimmed];
    setTags(next);
    setNewTag("");
    saveAfterStateUpdate();
  };

  const handleRemoveTag = (tag: string) => {
    const next = tags.filter((t) => t !== tag);
    setTags(next);
    saveAfterStateUpdate();
  };

  const insertMarkdownAtCursor = useCallback(async (markdown: string) => {
    const blocks = await Promise.resolve(editor.tryParseMarkdownToBlocks(markdown));
    if (!Array.isArray(blocks) || blocks.length === 0) return;

    const pos = editor.getTextCursorPosition();
    const cur = pos.block;
    const isEmpty =
      cur.type === "paragraph" &&
      Array.isArray(cur.content) &&
      (cur.content.length === 0 ||
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        (cur.content as any[]).every((content) => content.type === "text" && content.text === ""));

    if (isEmpty) {
      editor.replaceBlocks([cur], blocks as Parameters<typeof editor.replaceBlocks>[1]);
    } else {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      editor.insertBlocks(blocks as any, cur, "after");
    }
    incrementChangeCount();
    triggerAutoSave();
  }, [editor, incrementChangeCount]);

  const handleInsertReferenceSnippet = useCallback((
    text: string,
    source: { title: string; ref: string },
    mode: "plain" | "citation",
  ) => {
    const trimmed = text.trim();
    if (!trimmed) return;
    const markdown = mode === "citation"
      ? `${trimmed}\n\n> 来源：${source.title}\n> ${source.ref}`
      : trimmed;
    void insertMarkdownAtCursor(markdown);
    showCopyToast(mode === "citation" ? "已插入引用片段" : "已插入片段");
  }, [insertMarkdownAtCursor]);

  useEffect(() => {
    const handleOpenKbReference = (event: Event) => {
      const detail = (event as CustomEvent<{ bookId?: string; path?: string }>).detail;
      if (!detail?.bookId || !detail.path) return;
      setPendingKbReference({ bookId: detail.bookId, path: detail.path });
      setReferencePanelOpen(true);
    };
    window.addEventListener("inknote:open-kb-reference", handleOpenKbReference);
    return () => window.removeEventListener("inknote:open-kb-reference", handleOpenKbReference);
  }, []);

  const cleanupImeArtifactBlocks = useCallback(() => {
    if (!isImeCompositionActiveOrRecent(1500)) return false;

    // BlockNote 的真实 IME 拆块场景中，确认后的中文会位于 next block，
    // 光标也会跟着停在 next。若光标仍在 current（例如用户在两段已有文字
    // 之间插入空行并输入拼音），next 只是原本下一行，绝不能合并或移动它。
    const cursorBlockId = editor.getTextCursorPosition().block.id;

    const checkBlockList = (blocks: Block[]): boolean => {
      // 先检查当前层的相邻 block 对
      for (let i = 0; i < blocks.length - 1; i += 1) {
        const current = blocks[i];
        const next = blocks[i + 1];
        if (!isInlineTextBlock(current) || !isInlineTextBlock(next)) continue;
        if (next.id !== cursorBlockId) continue;

        const currentText = getInlineBlockText(current).trim();
        const nextText = getInlineBlockText(next).trim();
        if (!isShortLatinImeArtifact(currentText) || !hasCjkText(nextText)) continue;

        // current 是用户原本在敲的块（标题/引用/列表等，残留了拼音），next 是被
        // 拆出去、装着确认中文的块。保留 current 的类型，把中文内容搬回来，删掉 next，
        // 这样标题/引用不会被降级成普通段落。
        editor.updateBlock(current, {
          content: (next as { content?: unknown }).content as never,
        });
        editor.removeBlocks([next]);
        // 把光标移回原块末尾，否则删掉 next 后光标会停在下一行，看起来像”另起一行”。
        editor.setTextCursorPosition(current, "end");
        return true;
      }
      // 再递归进入每个 block 的 children（处理 toggle heading/list 内部的嵌套块）
      for (const block of blocks) {
        const children = (block as { children?: Block[] }).children;
        if (children && children.length > 0) {
          if (checkBlockList(children)) return true;
        }
      }
      return false;
    };

    return checkBlockList(editor.document as Block[]);
  }, [editor]);

  const handleEditorChange = useCallback(() => {
    if (isLoadingRef.current) {
      console.debug("[autosave] handleEditorChange 跳过：isLoadingRef 仍为 true");
      return;
    }
    if (cleanupImeArtifactBlocks()) return;

    if (isImeCompositionActiveOrRecent()) {
      const loadId = loadIdRef.current;
      setTimeout(() => {
        if (loadId !== loadIdRef.current || isLoadingRef.current) return;
        if (cleanupImeArtifactBlocks()) return;
        incrementChangeCount();
        triggerAutoSave();
        schedulePageBoundaryMeasure();
        scheduleCharCountSync();
      }, 120);
      return;
    }

    incrementChangeCount();
    triggerAutoSave();
    schedulePageBoundaryMeasure();
    scheduleCharCountSync();
  }, [cleanupImeArtifactBlocks, incrementChangeCount, scheduleCharCountSync, schedulePageBoundaryMeasure]);

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const getSlashMenuItems = useCallback(async (query: string): Promise<any[]> => {
    const tr = useI18n.getState().t;
    const defaults = await getDefaultReactSlashMenuItems(editor);
    const all = attachShortcuts([...defaults, ...buildCustomSlashItems(editor, tr)]);

    if (query) {
      const q = query.toLowerCase();
      return all.filter(
        (item) =>
          item.title.toLowerCase().includes(q) ||
          (item.aliases ?? []).some((a: string) => a.toLowerCase().includes(q))
      );
    }

    // Default top-level main menu: basic blocks + sub-menu trigger buttons
    const basic = all.filter((item) => {
      const isH = isHeadingSubmenuItem(item.title);
      const isM = isMediaItem(item.title, item.aliases ?? []);
      const isC = isCustomItem(item.title, item.aliases ?? []);
      return !isH && !isM && !isC;
    });

    const triggers = [
      {
        title: tr("slash_menu.headings_submenu"),
        hint: tr("slash_menu.headings_submenu_hint"),
        icon: <span className="text-sm font-bold">H2</span>,
        group: tr("slash_menu.group_submenus") || "二级菜单",
        aliases: ["headings", "title", "subtitle", "h2", "h3", "标题", "二级标题", "三级标题", "副标题", "二级菜单"],
        isSubMenuTrigger: true,
        subMenuItems: all
          .filter((item) => isHeadingSubmenuItem(item.title))
          .map((subItem) => ({
            ...subItem,
            group: tr("slash_menu.headings_submenu"),
          })),
      },
      {
        title: tr("slash_menu.media_submenu"),
        hint: tr("slash_menu.media_submenu_hint"),
        icon: <span className="text-base">🖼️</span>,
        group: tr("slash_menu.group_submenus") || "二级菜单",
        aliases: ["media", "image", "video", "file", "diagram", "mermaid", "d2", "excalidraw", "媒体", "图表"],
        isSubMenuTrigger: true,
        subMenuItems: all
          .filter((item) => isMediaItem(item.title, item.aliases ?? []))
          .map((subItem) => ({
            ...subItem,
            group: tr("slash_menu.media_submenu"),
          })),
      },
      {
        title: tr("slash_menu.custom_submenu"),
        hint: tr("slash_menu.custom_submenu_hint"),
        icon: <span className="text-base">⚙️</span>,
        group: tr("slash_menu.group_submenus") || "二级菜单",
        aliases: ["custom", "columns", "comment", "layout", "sql", "query", "database", "自定义", "排版", "数据查询", "数据库"],
        isSubMenuTrigger: true,
        subMenuItems: all
          .filter((item) => isCustomItem(item.title, item.aliases ?? []))
          .map((subItem) => ({
            ...subItem,
            group: tr("slash_menu.custom_submenu"),
          })),
      },
    ];

    return [...basic, ...triggers];
  }, [editor, appLocale]); // appLocale 变化时才更新菜单文字与层级

  const getWikiLinkItems = useCallback(async (query: string): Promise<WikiLinkSuggestion[]> => {
    if (!query.startsWith("[")) return [];
    const search = query.slice(1).trim().toLocaleLowerCase();
    return notes
      .filter((note) => note.id !== currentNote?.id)
      .filter((note) => !search
        || note.title.toLocaleLowerCase().includes(search)
        || note.id.toLocaleLowerCase().includes(search))
      .slice(0, 12)
      .map((note) => ({
        id: note.id,
        title: note.title || "无标题",
        path: note.id,
        onItemClick: () => {
          const displayText = note.title || note.id;
          const hasDuplicateTitle = notes.some(
            (candidate) => candidate.id !== note.id && candidate.title.trim() === note.title.trim(),
          );
          const target = hasDuplicateTitle
            ? note.id.replace(/\.md$/i, "")
            : displayText;
          editor.insertInlineContent([{
            type: "link",
            href: wikiLinkHref(target),
            content: displayText,
          }], { updateSelection: true });
        },
      }));
  }, [currentNote?.id, editor, notes]);

  if (!currentNote) return <WorkspaceHome />;

  const saveIndicator =
    saveStatus === "saving"
      ? "保存中…"
      : saveError
        ? "保存失败，点击重试"
        : saveStatus === "unsaved"
          ? "● 未保存"
          : "已保存";

  const saveIndicatorColor =
    saveError
      ? "text-error"
      : saveStatus === "unsaved"
        ? "text-amber-600 dark:text-amber-300"
        : saveStatus === "saving"
          ? "text-on-surface-variant/50"
          : "text-primary/60";

  const canRetrySave = saveStatus === "unsaved";

  const annotationMeta = currentNote.front_matter.annotation;
  const annotationInvalid = false;
  const hasAnnotation = Boolean(annotationDoc?.strokes.length || annotationMeta);
  const isHandwriting = currentNote.front_matter.note_type === "handwriting";
  const colorHex = color ? NOTE_COLORS.find((c) => c.value === color)?.hex : undefined;
  const isEditorReady = readyLoadVersion === editorLoadVersion;

  // 加密锁屏
  if (currentNote.is_locked) {
    return (
      <div className="flex-1 min-w-0 w-full flex flex-col items-center justify-center h-full bg-background overflow-y-auto">
        <div className="flex flex-col items-center py-16 px-8 w-full">
          <button
            onClick={() => openEncryptionDialog("unlock")}
            className="text-center space-y-4 group cursor-pointer focus:outline-none"
          >
            <div className="w-16 h-16 rounded-2xl bg-amber-500/10 flex items-center justify-center mx-auto transition-colors group-hover:bg-amber-500/20">
              <Lock size={26} className="text-amber-500" />
            </div>
            <div>
              <p className="text-base font-medium text-on-surface">此笔记已加密</p>
              <p className="text-xs text-on-surface-variant/50 mt-1">点击输入密码解锁</p>
            </div>
          </button>
          <NoteGitHistoryPanel noteId={currentNote.id} />
        </div>
        {encryptionDialogMode && (
          <EncryptionDialog
            mode={encryptionDialogMode}
            noteId={currentNote.id}
            onClose={closeEncryptionDialog}
            onSuccess={(updatedNote) => {
              setCurrentNote(updatedNote);
              closeEncryptionDialog();
            }}
          />
        )}
      </div>
    );
  }

  // 手写笔记：全屏画布，无 BlockNote 编辑器
  if (isHandwriting) {
    const paperIsDark = !colorEinkMode && resolvedTheme === "dark";
    const hwCanvasStyle: CSSProperties = {
      ...(paper ? { ...getPaperBg(paper, paperIsDark, hwZoom), backgroundAttachment: "local" } : {}),
      ...(colorHex
        ? { backgroundColor: `color-mix(in srgb, ${colorHex} 10%, ${paperIsDark ? "#1e1e1e" : "#eeede4"})` }
        : {}),
    };
    return (
      <div className={`handwriting-editor-shell flex-1 min-w-0 flex flex-col h-full overflow-hidden${colorEinkMode ? " editor-color-eink" : ""}`}>
        {/* 顶栏：标题 + 颜色 + 底纹 + 加密 + 保存指示 */}
        <div className="relative flex items-center px-4 py-2 border-b border-outline-variant/10 gap-2 flex-shrink-0">
          <input
            type="text"
            className="flex-1 bg-transparent text-[15px] font-semibold text-on-surface outline-none placeholder:text-on-surface-variant/30"
            value={title}
            onChange={(e) => { setTitle(e.target.value); triggerAutoSave(); }}
            onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }}
            placeholder="无标题"
          />
          {/* 颜色按钮 */}
          <div className="relative shrink-0">
            <button
              onClick={() => { setShowColorPicker((v) => !v); setShowPaperPicker(false); }}
              className="p-1.5 rounded-lg hover:bg-surface-container transition-colors flex items-center gap-1"
              title="背景颜色"
            >
              <Palette size={13} className="text-on-surface-variant" />
              <span
                className="w-3 h-3 rounded-full border border-outline-variant/40"
                style={{ backgroundColor: colorHex ?? "transparent" }}
              />
            </button>
            {showColorPicker && (
              <div className="absolute top-full right-0 mt-1 z-50 bg-surface-container border border-outline-variant/20 rounded-xl shadow-xl p-3 flex flex-wrap gap-1.5 min-w-[140px]">
                <button
                  onClick={() => { handleColorChange(undefined); setShowColorPicker(false); }}
                  className="w-5 h-5 rounded-full border border-outline-variant/40 flex items-center justify-center text-on-surface-variant/40 hover:bg-surface-variant/50 transition-colors"
                  title="清除颜色"
                >
                  <X size={9} />
                </button>
                {NOTE_COLORS.map(({ value, hex }) => (
                  <button
                    key={value}
                    title={value}
                    onClick={() => { handleColorChange(value); setShowColorPicker(false); }}
                    className="w-5 h-5 rounded-full transition-all hover:scale-110"
                    style={{
                      backgroundColor: hex,
                      outline: color === value ? `2px solid ${hex}` : "none",
                      outlineOffset: "2px",
                    }}
                  />
                ))}
              </div>
            )}
          </div>
          {/* 底纹按钮 */}
          <div className="relative shrink-0">
            <button
              onClick={() => { setShowPaperPicker((v) => !v); setShowColorPicker(false); }}
              className="p-1.5 rounded-lg hover:bg-surface-container transition-colors flex items-center gap-1"
              title="背景底纹"
            >
              <FileText size={13} className="text-on-surface-variant" />
              {paper && <span className="text-[9px] text-on-surface-variant/60">{PAPER_OPTIONS.find((p) => p.value === paper)?.label}</span>}
            </button>
            {showPaperPicker && (
              <div className="absolute top-full right-0 mt-1 z-50 bg-surface-container border border-outline-variant/20 rounded-xl shadow-xl p-3 flex gap-1.5 min-w-[120px]">
                <button
                  onClick={() => { handlePaperChange(undefined); setShowPaperPicker(false); }}
                  className="h-7 w-7 rounded-md border border-outline-variant/30 flex items-center justify-center text-on-surface-variant/40 hover:bg-surface-container transition-colors"
                  title="无底纹"
                >
                  <X size={10} />
                </button>
                {PAPER_OPTIONS.map(({ value, label, icon }) => (
                  <button
                    key={value}
                    title={label}
                    onClick={() => { handlePaperChange(value); setShowPaperPicker(false); }}
                    className="h-7 w-7 rounded-md flex items-center justify-center transition-all hover:bg-surface-container"
                    style={{
                      color: "var(--inknode-note-meta)",
                      outline: paper === value ? "2px solid var(--color-primary)" : "1px solid color-mix(in srgb, var(--ink-outline-variant) 35%, transparent)",
                      outlineOffset: "-1px",
                    }}
                  >
                    {icon}
                  </button>
                ))}
              </div>
            )}
          </div>
          {/* 加密按钮 */}
          <button
            onClick={() => { if (!currentNote.front_matter.encrypted) openEncryptionDialog("encrypt"); }}
            className={['p-1.5 rounded-lg transition-colors shrink-0', !currentNote.front_matter.encrypted && 'hover:bg-surface-container'].filter(Boolean).join(' ')}
            title={currentNote.front_matter.encrypted ? "已加密" : "加密笔记"}
          >
            <Lock size={13} className={currentNote.front_matter.encrypted ? "text-amber-500" : "text-on-surface-variant/50"} />
          </button>
        </div>
        {/* 全屏手写画布区 */}
        <div className="flex-1 relative overflow-hidden">
          {/* 工具栏 slot — absolute 浮在画布顶部，不在滚动容器内，不随画布横向滚动 */}
          <div id="hw-toolbar-slot" className="absolute top-0 left-0 right-0 z-50 flex justify-center pt-2 pb-1 pointer-events-none" />
          <div className="handwriting-editor-canvas absolute inset-0 overflow-auto" style={hwCanvasStyle}>
          {!currentNote.id && (
            <div className="absolute inset-0 z-10 flex items-center justify-center pointer-events-none">
              <p className="text-[13px] text-on-surface-variant/40 select-none">输入标题后即可开始绘图</p>
            </div>
          )}
          {annotationLoading && (
            <div className="absolute inset-0 z-10 flex items-center justify-center pointer-events-none">
              <p className="rounded-lg border border-outline-variant/20 bg-surface-container/90 px-3 py-2 text-[13px] text-on-surface-variant/70 shadow-sm">
                正在加载手写内容…
              </p>
            </div>
          )}
          <Suspense fallback={null}>
            <HandwritingLayerLazy
              document={annotationDoc}
              contentHash={annotationContentHash}
              noteId={currentNote.id}
              active={true}
              visible={annotationVisible}
              invalid={false}
              disabled={!currentNote.id || annotationLoading}
              onActiveChange={() => {}}
              onVisibleChange={setAnnotationVisible}
              onDocumentChange={handleAnnotationDocumentChange}
              onClear={handleClearAnnotation}
              onZoomChange={setHwZoom}
            />
          </Suspense>
          </div>
        </div>
        {encryptionDialogMode && (
          <EncryptionDialog
            mode={encryptionDialogMode}
            noteId={currentNote.id}
            onClose={closeEncryptionDialog}
            onSuccess={(updatedNote) => {
              setCurrentNote(updatedNote);
              closeEncryptionDialog();
            }}
          />
        )}
      </div>
    );
  }

  const editorStyle: CSSProperties = {
    ...(layoutStyle === "custom" ? getTypographyVariables(typographyConfig) : {}),
    ...(colorHex
      ? { backgroundColor: `color-mix(in srgb, ${colorHex} 8%, var(--ink-background))` }
      : {}),
  };
  // A full-height backdrop-filter layer becomes disproportionately expensive in
  // WKWebView for long notes. Keep the visual material, but let CSS swap to a
  // static glass treatment once the document has enough content to matter.
  const useGlassPerformanceMode = charCount > 12_000;

  return (
    <div
      className={`note-editor-shell relative flex-1 min-w-0 flex flex-col h-full overflow-hidden layout-${layoutStyle}${showLineNumbers ? " show-line-numbers" : ""}${showWritingComments ? "" : " hide-writing-comments"}${useGlassPerformanceMode ? " editor-glass-performance-mode" : ""}${colorEinkMode ? " editor-color-eink" : ""}`}
      style={editorStyle}
    >
      {/* WorkspaceHome 覆盖层：保持 BlockNoteView 始终挂载，避免重挂载时自定义 block NodeView 初始化失败 */}
      {workspaceHomeVisible && (
        <div className="absolute inset-0 z-50 bg-background">
          <WorkspaceHome />
        </div>
      )}
      {/* 页内搜索浮层 */}
      {inPageSearchOpen && (
        <InPageSearch
          term={inPageTerm}
          onTermChange={setInPageTerm}
          onClose={closeInPageSearch}
          matchCount={matchCount}
          currentMatch={matchCount === 0 ? 0 : currentMatchIdx + 1}
          onNext={() => goToMatch(1)}
          onPrev={() => goToMatch(-1)}
        />
      )}

      <div className="flex-1 min-h-0 flex overflow-hidden">
      <div
        ref={scrollContainerRef}
        className={[
          "note-editor-scroll-area flex-1 min-w-0 overflow-y-auto",
          pageMode === "multi" ? "bg-[#d4d4d4] dark:bg-[#2a2a2a]" : "",
        ].join(" ")}
        style={paper && pageMode !== "multi" ? { ...getPaperBg(paper, resolvedTheme === "dark"), backgroundAttachment: "local" } : undefined}
      >
        <div
          ref={contentAreaRef}
          className={pageMode === "multi"
            ? "note-editor-content-area note-editor-content-area--paged w-[794px] mx-auto py-10"
            : "note-editor-content-area max-w-[760px] mx-auto px-8 py-14 md:px-10 md:py-16"}
          style={{
            zoom: editorZoom === "small" ? 0.75 : editorZoom === "large" ? 1.25 : 1.0
          }}
        >
          {/* Meta row */}
          <div className="note-editor-meta flex items-center gap-2 mb-8 flex-wrap">
            {/* Tags 可编辑 */}
            {tags.map((tag) => (
              <span
                key={tag}
                className="note-editor-tag group"
              >
                #{tag}
                <button
                  onClick={() => handleRemoveTag(tag)}
                  className="opacity-0 group-hover:opacity-100 hover:text-error transition-opacity flex items-center justify-center ml-0.5"
                  title="删除标签"
                >
                  <X size={10} />
                </button>
              </span>
            ))}
            {/* 添加 tag 输入框 */}
            <input
              value={newTag}
              onChange={(e) => setNewTag(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === ",") {
                  e.preventDefault();
                  handleAddTag();
                }
              }}
              onBlur={handleAddTag}
              placeholder="+ 标签"
              className="note-editor-tag-input"
            />

            {currentNote.front_matter.source && (
              <a
                className="note-source-link inline-flex items-center gap-1 text-2xs font-medium truncate max-w-[260px]"
                href={currentNote.front_matter.source}
                title={currentNote.front_matter.source}
              >
                <ExternalLink size={11} />
                来源
              </a>
            )}

            {/* 右侧操作区：更多 */}
            <div className="ml-auto flex items-center gap-1.5 flex-shrink-0">
              <button
                type="button"
                onClick={() => setShowWritingComments((v) => !v)}
                className={`w-7 h-7 rounded-md flex items-center justify-center transition-colors ${
                  showWritingComments
                    ? "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
                    : "bg-primary/10 text-primary"
                }`}
                title={
                  showWritingComments
                    ? t("topbar.writing_comments_visible")
                    : t("topbar.writing_comments_hidden")
                }
              >
                <MessageSquare size={15} />
              </button>
              <button
                type="button"
                onClick={() => setReferencePanelOpen((open) => !open)}
                className={`w-7 h-7 rounded-md flex items-center justify-center transition-colors ${
                  referencePanelOpen
                    ? "bg-primary/10 text-primary"
                    : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
                }`}
                title="打开参考面板"
              >
                <PanelRightOpen size={15} />
              </button>
              <div ref={copyMenuRef} className="relative">
                <button
                  data-testid="editor-note-actions-button"
                  onClick={() => setCopyMenuOpen((o) => !o)}
                  className={`w-7 h-7 rounded-md flex items-center justify-center transition-colors ${
                    copyMenuOpen
                      ? "bg-primary/10 text-primary"
                      : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
                  }`}
                  title="笔记操作"
                >
                  <MoreVertical size={15} />
                </button>
                {copyMenuOpen && (
                  <div className="absolute right-0 top-full mt-1.5 z-[200] bg-surface border border-outline-variant/20 rounded-xl shadow-xl py-1.5 min-w-[230px] overflow-hidden">
                    <div className="px-3 py-2">
                      <button
                        onClick={() => {
                          setShowColorPicker((v) => !v);
                          setShowPaperPicker(false);
                        }}
                        className="flex items-center justify-between w-full text-left text-[12px] text-on-surface hover:text-primary transition-colors"
                      >
                        <span className="inline-flex items-center gap-2">
                          <Palette size={13} />
                          设置背景颜色
                        </span>
                        <span
                          className="w-3.5 h-3.5 rounded-full border border-outline-variant/40"
                          style={{ backgroundColor: color ? NOTE_COLORS.find((c) => c.value === color)?.hex : "transparent" }}
                        />
                      </button>
                      {showColorPicker && (
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <button
                            onClick={() => { handleColorChange(undefined); setShowColorPicker(false); }}
                            className="w-5 h-5 rounded-full border border-outline-variant/40 flex items-center justify-center text-on-surface-variant/40 hover:bg-surface-container transition-colors"
                            title="清除颜色"
                          >
                            <X size={9} />
                          </button>
                          {NOTE_COLORS.map(({ value, hex }) => (
                            <button
                              key={value}
                              title={value}
                              onClick={() => { handleColorChange(value); setShowColorPicker(false); }}
                              className="w-5 h-5 rounded-full transition-all hover:scale-110"
                              style={{
                                backgroundColor: hex,
                                outline: color === value ? `2px solid ${hex}` : "none",
                                outlineOffset: "2px",
                              }}
                            />
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="px-3 py-2 border-t border-outline-variant/10">
                      <button
                        onClick={() => {
                          setShowPaperPicker((v) => !v);
                          setShowColorPicker(false);
                        }}
                        className="flex items-center justify-between w-full text-left text-[12px] text-on-surface hover:text-primary transition-colors"
                      >
                        <span className="inline-flex items-center gap-2">
                          <FileText size={13} />
                          设置背景纹理
                        </span>
                        <span className="text-[11px] text-on-surface-variant/50">
                          {paper ? PAPER_OPTIONS.find((p) => p.value === paper)?.label : "无"}
                        </span>
                      </button>
                      {showPaperPicker && (
                        <div className="mt-2 grid grid-cols-5 gap-1">
                          <button
                            onClick={() => { handlePaperChange(undefined); setShowPaperPicker(false); }}
                            className="h-7 rounded-md border border-outline-variant/30 flex items-center justify-center text-on-surface-variant/40 hover:bg-surface-container transition-colors"
                            title="无纸张"
                          >
                            <X size={10} />
                          </button>
                          {PAPER_OPTIONS.map(({ value, label, icon }) => (
                            <button
                              key={value}
                              title={label}
                              onClick={() => { handlePaperChange(value); setShowPaperPicker(false); }}
                              className="h-7 rounded-md flex items-center justify-center transition-all hover:bg-surface-container"
                              style={{
                                color: "var(--inknode-note-meta)",
                                outline: paper === value ? "2px solid var(--color-primary)" : "1px solid color-mix(in srgb, var(--ink-outline-variant) 35%, transparent)",
                                outlineOffset: "-1px",
                              }}
                            >
                              {icon}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="px-3 py-2 border-t border-outline-variant/10">
                      <div className="flex items-center justify-between w-full text-[12px] text-on-surface">
                        <span className="inline-flex items-center gap-2">
                          <ZoomIn size={13} className="text-on-surface-variant/70" />
                          {t("topbar.page_zoom")}
                        </span>
                        <div className="flex items-center gap-0.5 bg-surface-container p-0.5 rounded-lg border border-outline-variant/10 select-none">
                          {(["small", "medium", "large"] as const).map((z) => (
                            <button
                              key={z}
                              type="button"
                              onClick={() => handleZoomChange(z)}
                              className={`px-2 py-0.5 rounded-md text-[10px] font-medium transition-colors ${
                                editorZoom === z
                                  ? "bg-primary text-primary-content shadow-sm"
                                  : "text-on-surface-variant hover:bg-surface-variant/50"
                              }`}
                            >
                              {t(`topbar.zoom_${z}` as any)}
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="my-1 border-t border-outline-variant/10" />

                    <button
                      type="button"
                      onMouseEnter={prefetchPageAnnotationEditor}
                      onClick={() => {
                        setCopyMenuOpen(false);
                        setShowColorPicker(false);
                        setShowPaperPicker(false);
                        startAnnotationMode();
                      }}
                      disabled={!currentNote.id}
                      className="flex items-center gap-2 w-full px-3 py-2 text-left text-[12px] text-on-surface hover:bg-surface-container disabled:opacity-40 transition-colors"
                    >
                      <PenLine size={13} />
                      {annotationInvalid ? "批注失效" : hasAnnotation ? "继续批注" : "添加批注"}
                    </button>
                    <div className="my-1 border-t border-outline-variant/10" />
                    <button
                      onClick={handleCopyMd}
                      className="flex items-center gap-2 w-full px-3 py-2 text-left text-[12px] text-on-surface hover:bg-surface-container transition-colors"
                    >
                      <Clipboard size={13} />
                      复制为 Markdown
                    </button>
                    <button
                      onClick={handleCopyHtml}
                      className="flex items-center gap-2 w-full px-3 py-2 text-left text-[12px] text-on-surface hover:bg-surface-container transition-colors"
                    >
                      <Clipboard size={13} />
                      复制为 HTML
                    </button>
                  </div>
                )}
              </div>
            </div>

            {/* 复制 toast */}
            {copyToast && (
              <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[10000] bg-on-surface text-surface text-[12px] px-3 py-1.5 rounded-lg shadow-lg pointer-events-none">
                {copyToast}
              </div>
            )}
          </div>

          {/* Title */}
          <textarea
            ref={titleRef}
            className="note-title-input w-full text-[36px] leading-tight font-bold bg-transparent border-none outline-none mb-10"
            value={title}
            rows={1}
            onChange={(e) => {
              setTitle(e.target.value);
              triggerAutoSave();
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
            placeholder="无标题"
          />

          {/* BlockNote editor */}
          {currentNote.front_matter.encrypted && (
            <div className="mb-4 rounded border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
              图片附件不会随笔记正文加密，将以明文文件保存在当前 Vault。
            </div>
          )}
          {annotationError && (
            <div className="mb-4 rounded border border-error/25 bg-error/10 px-3 py-2 text-xs text-error">
              {annotationError}
            </div>
          )}

          {/* 分段加载横幅：大文件时提示已加载行数，提供"加载更多"和"在系统应用中打开"按钮 */}
          {largeTotalLines > 0 && (
            <div className="mb-4 flex items-center justify-between gap-3 rounded border border-warning/30 bg-warning/10 px-3 py-2 text-xs">
              <span className="text-base-content/60">
                此笔记共约 <b>{largeTotalLines.toLocaleString()}</b> 行，编辑器已加载前{" "}
                <b>{largeLoadedLines.toLocaleString()}</b> 行。保存时剩余内容自动保留。
              </span>
              <div className="flex shrink-0 items-center gap-2">
                {currentNote.path && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-xs gap-1"
                    onClick={() => shellOpen(currentNote.path).catch(console.error)}
                    title="在系统默认程序中打开完整文件"
                  >
                    <FolderOpen size={12} />
                    系统编辑器
                  </button>
                )}
                {remainingLargeBodyRef.current ? (
                  <button
                    type="button"
                    className="btn btn-warning btn-xs gap-1"
                    onClick={handleLoadMoreChunk}
                    disabled={isLoadingMoreChunk}
                  >
                    {isLoadingMoreChunk ? (
                      <span className="loading loading-spinner loading-xs" />
                    ) : null}
                    加载更多
                  </button>
                ) : (
                  <span className="opacity-50">已全部加载</span>
                )}
              </div>
            </div>
          )}

          <div
            ref={(el) => {
              (editorContainerRef as React.MutableRefObject<HTMLDivElement | null>).current = el;
              (editorWrapperRef as React.MutableRefObject<HTMLDivElement | null>).current = el;
            }}
            className={[
              "note-editor-surface relative",
              pageMode === "multi"
                ? "bg-white dark:bg-[#1e1e1e] shadow-[0_2px_12px_rgba(0,0,0,0.18)] px-[80px] py-[72px] min-h-[1123px]"
                : "",
            ].join(" ")}
            style={
              pageMode === "multi"
                ? {
                    ...(paper ? getPaperBg(paper, resolvedTheme === "dark") : {}),
                    ...(colorHex
                      ? { backgroundColor: `color-mix(in srgb, ${colorHex} 8%, ${resolvedTheme === "dark" ? "#1e1e1e" : "white"})` }
                      : {}),
                  }
                : undefined
            }
          >
            {/* A4 页边界指示器 overlay */}
            {pageMode === "multi" && pageBoundaries.map((y, i) => (
              <div
                key={y}
                className="pointer-events-none absolute left-0 right-0 z-10 flex items-center"
                style={{ top: y }}
              >
                <div className="flex-1 border-t border-dashed border-on-surface-variant/25 dark:border-white/10" />
                <span className="mx-3 shrink-0 text-[10px] font-medium tracking-widest text-on-surface-variant/35 dark:text-white/20 select-none">
                  第 {i + 2} 页
                </span>
                <div className="flex-1 border-t border-dashed border-on-surface-variant/25 dark:border-white/10" />
              </div>
            ))}
            {!isEditorReady && (
              <div
                className="pointer-events-none absolute inset-x-0 top-3 z-20 flex justify-center text-[11px] text-on-surface-variant/45"
                role="status"
              >
                正在准备编辑器…
              </div>
            )}
            <div
              className={isEditorReady ? "" : "invisible pointer-events-none"}
              aria-busy={!isEditorReady}
            >
              <NoteEditorBoundary
                key={`${currentNote.id || currentNote.created_at}:${editorLoadVersion}`}
                body={currentNote.body}
                onReload={() => { if (currentNote.id) void openNote(currentNote.id); }}
              >
                <BlockNoteView
                  editor={editor}
                  theme={colorEinkMode ? "light" : resolvedTheme}
                  editable={!annotationActive && isEditorReady}
                  slashMenu={false}
                  linkToolbar={false}
                  formattingToolbar={false}
                  onChange={handleEditorChange}
                >
                  <LinkToolbarController linkToolbar={InkNoteLinkToolbar} />
                  <FormattingToolbarController formattingToolbar={InkNoteFormattingToolbar} />
                  <SuggestionMenuController
                    triggerCharacter="/"
                    getItems={getSlashMenuItems}
                    suggestionMenuComponent={(props) => (
                      <CustomSlashMenu
                        {...props}
                      />
                    )}
                  />
                  <SuggestionMenuController
                    triggerCharacter="["
                    minQueryLength={1}
                    getItems={getWikiLinkItems}
                    onItemClick={(item) => item.onItemClick()}
                    suggestionMenuComponent={WikiLinkMenu}
                  />
                </BlockNoteView>
              </NoteEditorBoundary>
            </div>
            {(annotationDoc || annotationActive) && (
              <PageAnnotationHost
                document={annotationDoc}
                contentHash={annotationContentHash}
                noteId={currentNote.id}
                active={annotationActive}
                visible={annotationVisible}
                invalid={annotationInvalid}
                disabled={!currentNote.id}
                onActiveChange={setAnnotationActive}
                onVisibleChange={setAnnotationVisible}
                onDocumentChange={handleAnnotationDocumentChange}
                onClear={handleClearAnnotation}
              />
            )}
          </div>

          {/* 字数统计 */}
          {charCount > 0 && (
            <div className="mt-10 pt-4 border-t border-outline-variant/10 flex items-center gap-4 text-2xs text-on-surface-variant/30 select-none">
              <span>{charCount.toLocaleString()} 字</span>
              <span>约 {Math.max(1, Math.ceil(charCount / 300))} 分钟阅读</span>
            </div>
          )}
        </div>
      </div>
      {referencePanelOpen && (
        <ReferencePanel
          notes={notes}
          currentNoteId={currentNote.id}
          initialKbReference={pendingKbReference}
          onClose={() => setReferencePanelOpen(false)}
          onInitialKbReferenceConsumed={() => setPendingKbReference(null)}
          onInsert={handleInsertReferenceSnippet}
        />
      )}
      </div>
      {!workspaceHomeVisible && (
        <button
          type="button"
          data-testid="note-save-status-button"
          onClick={() => {
            if (!canRetrySave) return;
            void runSaveRef.current?.({ force: true });
          }}
          disabled={!canRetrySave}
          className={`absolute bottom-5 right-5 z-40 inline-flex h-9 items-center gap-2 rounded-full border px-3.5 text-[11px] font-medium shadow-lg backdrop-blur-md transition-all ${
            canRetrySave
              ? "border-primary/25 bg-surface/95 hover:-translate-y-0.5 hover:border-primary/45 hover:shadow-xl"
              : "border-outline-variant/20 bg-surface/90 disabled:cursor-default"
          } ${saveIndicatorColor}`}
          title={canRetrySave ? "点击立即保存当前笔记" : saveIndicator}
        >
          {saveStatus === "saving" ? (
            <Loader2 size={13} className="animate-spin" />
          ) : saveError ? (
            <AlertCircle size={13} />
          ) : saveStatus === "unsaved" ? (
            <Save size={13} />
          ) : (
            <Check size={13} />
          )}
          <span>{saveIndicator}</span>
        </button>
      )}
      {encryptionDialogMode && (
        <EncryptionDialog
          mode={encryptionDialogMode}
          noteId={currentNote.id}
          onClose={closeEncryptionDialog}
          onSuccess={(updatedNote) => {
            setCurrentNote(updatedNote);
            closeEncryptionDialog();
          }}
        />
      )}
    </div>
  );
}
