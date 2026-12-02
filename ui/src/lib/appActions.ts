import { api } from "./tauri";
import {
  parseAppAction,
  type ActionStatus,
  type AppAction,
  type ReceiptCode,
} from "./appControl";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import {
  DOCUMENT_CAPABILITIES,
  getDocumentHandle,
  getDocumentState,
  getPresentationState,
  goToPage,
  isPresentationPath,
  readPageText,
  requestPresentation,
  resolvePresentationStep,
} from "./documentControl";
import {
  addAgentAttachment,
  appendAgentDraftText,
  inheritGlobalModel,
  removeAgentAttachment,
  replaceAgentDraftText,
  selectAgentConversation,
  setAgentEffort,
  setAgentModel,
  type AgentEditorCode,
} from "./agentEditor";
import { submitAgentMessage } from "./agentSubmit";
import {
  applyNavigationTarget,
  type NavigationGallerySection,
  type NavigationProjectTab,
} from "./navigationTarget";
import {
  activateLlmProfile,
  commitSettings,
  discardSettings,
  readSettings,
  stageSettings,
} from "./settingsControl";

export interface ActionOutcome {
  status: Exclude<ActionStatus, "accepted">;
  code: ReceiptCode;
  summary: string;
  result?: Record<string, unknown>;
}

const VIEWS = new Set<AppView>([
  "workspace",
  "gallery",
  "projects",
  "agent",
  "git",
  "settings",
  "inbox",
]);

/** 本 UI 实际能执行的 actionType。登记给 Host；未登记的动作不会被按 v2 分发过来。 */
const SUPPORTED_ACTIONS = [
  "navigation.open_view",
  "navigation.open_target",
  "workspace.open_file",
  "document.control",
  "agent.control",
  "agent.submit",
  "settings.open_tab",
  "settings.read",
  "settings.stage",
  "settings.commit",
  "settings.discard",
  "settings.activate",
  "voice.speak_text",
  "voice.announce",
];

function outcome(
  status: ActionOutcome["status"],
  code: ReceiptCode,
  summary: string,
  result?: Record<string, unknown>,
): ActionOutcome {
  return { status, code, summary, result };
}

/** 把文档控制面的错误码映射成回执码：页面越界属参数问题，不是「未就绪」。 */
/** 编辑器服务的错误码与回执码同名，缺省按内部错误处理；跨域拒绝走 policy_denied。 */
function editorReceiptCode(code: AgentEditorCode | undefined): ReceiptCode {
  return code ?? "internal_error";
}

function pageChangeCode(result: { code?: string }): ReceiptCode {
  if (result.code === "revision_conflict") return "revision_conflict";
  if (result.code === "page_out_of_range") return "invalid_args";
  return "not_ready";
}

/**
 * 把该页文本附进回执。
 *
 * 取不到时写 `pageTextUnavailable` 而不是省略字段：模型需要能区分
 * 「这页没内容」和「这个渲染器不给页级文本」，否则会把读不到当成空白页。
 */
async function attachPageText(
  result: Record<string, unknown>,
  page: number,
  includeText: boolean,
): Promise<Record<string, unknown>> {
  if (!includeText) return result;
  const pageText = await readPageText(page);
  if (pageText.ok && pageText.text) {
    result.pageText = pageText.text;
    if (pageText.truncated) result.pageTextTruncated = true;
  } else {
    result.pageTextUnavailable = pageText.code ?? "unsupported";
  }
  return result;
}

function wouldLeaveWorkspace(nextView: string | undefined): boolean {
  const ui = useUiStore.getState();
  return ui.view === "workspace" && nextView !== "workspace";
}

function dirtyBlocksNavigation(): boolean {
  return useFileStore.getState().dirty;
}

export async function executeAppAction(action: AppAction): Promise<ActionOutcome> {
  if (action.origin !== "user_delegated" || action.visibility !== "foreground") {
    return outcome(
      "rejected",
      "policy_denied",
      "background actions cannot take the foreground",
    );
  }

  if (!Number.isFinite(Date.parse(action.expiresAt)) || Date.parse(action.expiresAt) <= Date.now()) {
    return outcome("expired", "timeout", "action expired before UI execution");
  }

  switch (action.actionType) {
    case "document.control": {
      const kind = String(action.args.action ?? "");
      const page = typeof action.args.page === "number" ? action.args.page : null;
      // 默认带回该页文本：翻完就能讲，不必再读一遍整个文件。
      const includeText = action.args.include_text !== false;

      if (kind === "present") {
        const state = getDocumentState();
        if (!state) {
          return outcome("rejected", "not_found", "no document is open");
        }
        if (!DOCUMENT_CAPABILITIES.presentation) {
          return outcome("rejected", "unsupported", "this build cannot present documents");
        }
        if (!isPresentationPath(state.path)) {
          // 放映对分页文档技术上可行，但产品上只对演示文稿开放，避免给 PDF/Word
          // 用户一个语义不清的「放映」。要放开时改这一处即可。
          return outcome("rejected", "unsupported", "presentation is only available for pptx/ppt/odp");
        }
        if (page !== null && state.pageCount !== null && page > state.pageCount) {
          return outcome("rejected", "invalid_args", `document has only ${state.pageCount} pages`);
        }
        // pptx 有渲染器自带放映：它自己接管全屏与翻页键盘，比自建覆盖层可靠
        // （后者依赖 applyViewState，对 pptx 永远确认不到页）。
        const slideshow = getDocumentHandle()?.slideshow;
        if (slideshow?.available()) {
          const started = await slideshow.start(page);
          if (started) {
            const shown = getDocumentHandle()?.getViewState?.();
            const result = shown?.page ? await attachPageText(
              { presentation_requested: true, page: shown.page, pageCount: shown.pageCount }, shown.page, includeText,
            ) : { presentation_requested: true };
            return outcome(
              "completed",
              "ok",
              page !== null ? `presenting from page ${page}` : "presentation started by the renderer",
              result,
            );
          }
          return outcome("rejected", "not_ready", "the slideshow did not confirm its target slide");
        }
        if (/\.pptx$/i.test(state.path)) {
          return outcome("rejected", "not_ready", "the PPTX slideshow is still loading");
        }
        // 放映要渲染新实例再逐页到位，bridge 这一轮等不到结果；
        // 因此回执只声明「请求已送达」，页号由放映视图自己的到页确认负责。
        requestPresentation({ type: "present", page });
        return outcome(
          "completed",
          "ok",
          "presentation requested; the viewer confirms the page",
          { presentation_requested: true },
        );
      }

      if (kind === "exit_present") {
        const slideshow = getDocumentHandle()?.slideshow;
        if (slideshow?.isPresenting() && slideshow.exit()) {
          return outcome("completed", "ok", "presentation closed");
        }
        requestPresentation({ type: "exit" });
        return outcome("completed", "ok", "presentation exit requested");
      }

      if (kind === "next" || kind === "prev") {
        const delta = kind === "next" ? 1 : -1;
        // 渲染器放映中的翻页由它自己处理（ArrowRight / ArrowLeft）。
        const slideshow = getDocumentHandle()?.slideshow;
        if (slideshow?.isPresenting()) {
          const previousPage = getDocumentHandle()?.getViewState?.()?.page;
          const advanced = await (kind === "next" ? slideshow.next() : slideshow.previous());
          if (advanced) {
            const state = getDocumentHandle()?.getViewState?.();
            const boundary = previousPage !== undefined && previousPage === state?.page;
            const result = state?.page ? await attachPageText(
              { page: state.page, pageCount: state.pageCount, ...(boundary ? { boundary: true } : {}) }, state.page, includeText,
            ) : undefined;
            return outcome(
              "completed",
              "ok",
              boundary ? "already at the requested boundary" : kind === "next" ? "advanced to the next slide" : "went back one slide",
              result,
            );
          }
          return outcome("rejected", "not_ready", "the slideshow did not confirm its target slide");
        }
        if (getPresentationState().active) {
          requestPresentation({ type: "step", delta });
          return outcome("completed", "ok", "page step requested while presenting");
        }
        const state = getDocumentState();
        if (!state) {
          return outcome("rejected", "not_found", "no document is open");
        }
        const target = resolvePresentationStep(state.page ?? 1, state.pageCount, delta);
        if (!target.changed) {
          return outcome("completed", "ok", "already at the requested boundary");
        }
        const moved = await goToPage(target.page, state.revision);
        if (!moved.ok) {
          return outcome("rejected", pageChangeCode(moved), moved.summary ?? "page change was not confirmed");
        }
        const result = await attachPageText({ page: target.page }, target.page, includeText);
        return outcome("completed", "ok", `showing page ${target.page}`, result);
      }

      if (kind === "show_page") {
        const state = getDocumentState();
        if (!state) {
          return outcome("rejected", "not_found", "no document is open");
        }
        if (page === null) {
          return outcome("rejected", "invalid_args", "show_page requires page");
        }
        if (!Number.isInteger(page) || page < 1 || (state.pageCount !== null && page > state.pageCount)) {
          return outcome("rejected", "invalid_args", "page is outside the document's slide range");
        }
        // pptx 只能靠渲染器放映「看第 N 张」：从首页逐张推进，不依赖
        // viewState.pageCount（pptx 渲染器根本不上报它）。
        const slideshow = getDocumentHandle()?.slideshow;
        if (slideshow?.available() && page >= 1) {
          const started = await slideshow.start(page);
          if (started) {
            const result = await attachPageText(
              { page, pageCount: state.pageCount ?? undefined },
              page,
              includeText,
            );
            return outcome("completed", "ok", `presenting page ${page}`, result);
          }
          return outcome("rejected", "not_ready", "the slideshow did not confirm its target slide");
        }
        // 页面语义由渲染器决定：未就绪时让调用方重试；已就绪却没有页数，
        // 说明这个格式不分页（表格只有工作表）。盲试 applyViewState 会静默无效，
        // 而模型会以为翻页成功了。
        if (!state.ready) {
          return outcome("rejected", "not_ready", "document is still loading; retry once ready");
        }
        if (state.pageCount === null) {
          return outcome(
            "rejected",
            "unsupported",
            "this renderer reports no page count for this file; page navigation is unavailable",
          );
        }
        const moved = await goToPage(page, state.revision);
        if (!moved.ok) {
          return outcome("rejected", pageChangeCode(moved), moved.summary ?? "page change was not confirmed");
        }
        const result = await attachPageText(
          { page, pageCount: moved.pageCount ?? state.pageCount },
          page,
          includeText,
        );
        return outcome("completed", "ok", `showing page ${page}`, result);
      }

      return outcome("rejected", "invalid_args", "document action is not registered");
    }

    case "agent.submit": {
      const text = typeof action.args.text === "string" ? action.args.text : "";
      const conversationId =
        typeof action.args.conversation_id === "string" ? action.args.conversation_id : undefined;
      if (!text.trim()) {
        return outcome("rejected", "invalid_args", "agent.submit requires non-empty text");
      }
      const submitted = await submitAgentMessage({
        text,
        conversationId,
        // 动作发的是它自己那句话，不该顺手动用户输入框里的草稿。
        keepDraft: true,
      });
      if (submitted.status === "rejected") {
        return outcome("rejected", "not_ready", submitted.summary);
      }
      // started 与 queued 都算「已受理」，回执据实区分：一个在跑，一个在排队。
      return outcome("completed", "ok", submitted.summary, {
        status: submitted.status,
        runId: submitted.runId ?? null,
        queueItemId: submitted.queueItemId ?? null,
        conversationId: submitted.conversationId ?? null,
      });
    }

    case "agent.control": {
      const kind = String(action.args.action ?? "");
      const conversationId =
        typeof action.args.conversation_id === "string" ? action.args.conversation_id : undefined;

      if (kind === "select_conversation") {
        if (!conversationId) {
          return outcome(
            "rejected",
            "invalid_args",
            "select_conversation requires conversation_id",
          );
        }
        const selected = await selectAgentConversation(conversationId);
        if (!selected.ok) {
          return outcome(
            "rejected",
            editorReceiptCode(selected.code),
            selected.summary ?? "会话未切换",
          );
        }
        return outcome("completed", "ok", `selected conversation ${conversationId}`, {
          ...selected.snapshot,
        } as Record<string, unknown>);
      }

      if (kind === "set_model") {
        const provider = typeof action.args.provider === "string" ? action.args.provider : "";
        const model = typeof action.args.model === "string" ? action.args.model : "";
        if (!provider || !model) {
          return outcome("rejected", "invalid_args", "set_model requires provider and model");
        }
        const bound = await setAgentModel(provider, model, conversationId);
        if (!bound.ok) {
          return outcome("rejected", editorReceiptCode(bound.code), bound.summary ?? "模型未设置");
        }
        return outcome("completed", "ok", `conversation model set to ${provider}/${model}`, {
          ...bound.snapshot,
        } as Record<string, unknown>);
      }

      if (kind === "set_effort") {
        const effort = typeof action.args.effort === "string" ? action.args.effort : "";
        if (!effort) {
          return outcome("rejected", "invalid_args", "set_effort requires effort");
        }
        const applied = await setAgentEffort(effort, conversationId);
        if (!applied.ok) {
          return outcome(
            "rejected",
            editorReceiptCode(applied.code),
            applied.summary ?? "档位未修改",
          );
        }
        return outcome("completed", "ok", `effort set to ${effort}`, {
          ...applied.snapshot,
        } as Record<string, unknown>);
      }

      if (kind === "inherit_global") {
        const inherited = await inheritGlobalModel(conversationId);
        if (!inherited.ok) {
          return outcome(
            "rejected",
            editorReceiptCode(inherited.code),
            inherited.summary ?? "未解除会话模型绑定",
          );
        }
        return outcome("completed", "ok", "conversation inherits the global model", {
          ...inherited.snapshot,
        } as Record<string, unknown>);
      }

      if (kind === "add_attachment") {
        const path = typeof action.args.path === "string" ? action.args.path : "";
        if (!path) return outcome("rejected", "invalid_args", "add_attachment requires path");
        const added = await addAgentAttachment(path, conversationId);
        if (!added.ok) {
          return outcome("rejected", editorReceiptCode(added.code), added.summary ?? "附件未添加");
        }
        return outcome("completed", "ok", added.summary ?? `attached ${path}`, {
          attachment: added.attachment,
        });
      }

      if (kind === "remove_attachment") {
        const target = typeof action.args.path === "string" ? action.args.path : "";
        if (!target) return outcome("rejected", "invalid_args", "remove_attachment requires path");
        const removed = await removeAgentAttachment(target, conversationId);
        if (!removed.ok) {
          return outcome("rejected", editorReceiptCode(removed.code), removed.summary ?? "附件未移除");
        }
        return outcome("completed", "ok", removed.summary ?? `removed ${target}`);
      }

      if (kind === "append_text") {
        const text = typeof action.args.text === "string" ? action.args.text : "";
        if (!text) return outcome("rejected", "invalid_args", "append_text requires text");
        const appended = await appendAgentDraftText(text, conversationId);
        if (!appended.ok) {
          return outcome("rejected", editorReceiptCode(appended.code), appended.summary ?? "草稿未修改");
        }
        return outcome("completed", "ok", appended.summary ?? "draft appended", {
          ...appended.snapshot,
        });
      }

      if (kind === "replace_text") {
        const text = typeof action.args.text === "string" ? action.args.text : "";
        const expectedRevision =
          typeof action.args.expected_revision === "string" ? action.args.expected_revision : "";
        if (!expectedRevision) {
          return outcome("rejected", "invalid_args", "replace_text requires expected_revision");
        }
        const replaced = await replaceAgentDraftText(text, expectedRevision, conversationId);
        if (!replaced.ok) {
          return outcome("rejected", editorReceiptCode(replaced.code), replaced.summary ?? "草稿未替换");
        }
        return outcome("completed", "ok", replaced.summary ?? "draft replaced", {
          ...replaced.snapshot,
        });
      }

      return outcome("rejected", "invalid_args", "agent action is not registered");
    }

    case "voice.speak_text": {
      const { speakAgentText } = await import("./voice/controller");
      const controller = new AbortController();
      const { view, settingsTab } = useUiStore.getState();
      const unsubscribe = useUiStore.subscribe((state) => {
        if (state.view !== view || state.settingsTab !== settingsTab) controller.abort();
      });
      let playback;
      try { playback = await speakAgentText(action, controller.signal); }
      finally { unsubscribe(); }
      const status = playback.status === "interrupted" ? "needs_user" : playback.status;
      const code = status === "completed" ? "ok" : status === "expired" ? "timeout"
        : status === "needs_user" ? "user_confirmation_required" : "internal_error";
      return outcome(status, code, playback.message, { playback_completed: playback.playback_completed,
        interrupted: playback.status === "interrupted" });
    }
    case "voice.announce": {
      // 日程提醒播报：不要求前台运行中的对话，也不要求窗口可见。
      const { announceText } = await import("./voice/controller");
      const playback = await announceText(
        String(action.args.text ?? ""),
        String(action.args.tone ?? "自然"),
      );
      const status = playback.status === "interrupted" ? "needs_user" : playback.status;
      const code = status === "completed" ? "ok"
        : status === "needs_user" ? "user_confirmation_required"
        : status === "expired" ? "timeout" : "internal_error";
      return outcome(status, code, playback.message, {
        playback_completed: playback.playback_completed,
      });
    }
    case "navigation.open_view": {
      const view = String(action.args.view ?? "");
      if (!VIEWS.has(view as AppView)) {
        return outcome("rejected", "invalid_args", "view is not registered");
      }
      if (wouldLeaveWorkspace(view) && dirtyBlocksNavigation()) {
        return outcome(
          "needs_user",
          "dirty_document",
          "unsaved file changes must be saved or discarded first",
        );
      }
      await useUiStore.getState().setView(view as AppView);
      return outcome("completed", "ok", `opened view ${view}`, { view });
    }
    case "navigation.open_target": {
      const view = String(action.args.view ?? "");
      if (!VIEWS.has(view as AppView)) {
        return outcome("rejected", "invalid_args", "view is not registered");
      }
      // 与 open_view 同一套门控：离开工作区且文档有未保存修改时先让用户处理。
      if (wouldLeaveWorkspace(view) && dirtyBlocksNavigation()) {
        return outcome(
          "needs_user",
          "dirty_document",
          "当前文件有未保存的修改，切换前先保存或明确放弃",
        );
      }
      const target = await applyNavigationTarget({
        projectId:
          typeof action.args.projectId === "string" ? action.args.projectId : undefined,
        projectTab:
          typeof action.args.projectTab === "string"
            ? (action.args.projectTab as NavigationProjectTab)
            : undefined,
        gallerySection:
          typeof action.args.gallerySection === "string"
            ? (action.args.gallerySection as NavigationGallerySection)
            : undefined,
      });
      if (!target.ok) {
        return outcome(
          target.code === "dirty_document" ? "needs_user" : "rejected",
          target.code ?? "invalid_args",
          target.summary,
        );
      }
      useUiStore.getState().setView(view as AppView);
      // 回执带上切换后的真实位置：模型据此核对「确实停在需求页」，
      // 而不是只看动作是否成功。
      return outcome("completed", "ok", `${target.summary}; view=${view}`, {
        stoppedAt: { ...target.stoppedAt, view },
      });
    }
    case "workspace.open_file": {
      const path = String(action.args.path ?? "");
      if (action.projectId && action.projectId !== useFileStore.getState().projectId) {
        return outcome("rejected", "stale_context", "workspace project changed before file opening");
      }
      const current = useFileStore.getState().current?.relativePath;
      if (current !== path && dirtyBlocksNavigation()) {
        return outcome(
          "needs_user",
          "dirty_document",
          "unsaved file changes must be saved or discarded first",
        );
      }
      const opened = await useFileStore.getState().openFile(path, undefined, action.projectId);
      if (!opened) {
        if (action.projectId && action.projectId !== useFileStore.getState().projectId) {
          return outcome("rejected", "stale_context", "workspace project changed during file opening");
        }
        return outcome(
          "failed",
          "not_found",
          useFileStore.getState().openError || "file could not be opened",
        );
      }
      await useUiStore.getState().setView("workspace");
      return outcome("completed", "ok", `opened ${path}`, {
        path,
        line: action.args.line,
      });
    }
    case "settings.read": {
      const section = String(action.args.section ?? "");
      try {
        const snapshot = await readSettings(section);
        return outcome("completed", "ok", `读取 ${section} 当前配置`, { ...snapshot });
      } catch {
        return outcome("rejected", "unsupported", `未登记的设置组 ${section}`);
      }
    }
    case "settings.stage": {
      const section = String(action.args.section ?? "");
      const changes = (action.args.changes ?? {}) as Record<string, unknown>;
      const draftId = typeof action.args.draftId === "string" ? action.args.draftId : undefined;
      const staged = await stageSettings(section, changes, draftId);
      return staged.ok
        ? outcome("completed", "ok", staged.summary, { ...staged })
        : outcome("rejected", staged.code ?? "invalid_args", staged.summary, { ...staged });
    }
    case "settings.commit": {
      const section = String(action.args.section ?? "");
      const draftId = String(action.args.draftId ?? "");
      const draftRevision =
        typeof action.args.draftRevision === "number" ? action.args.draftRevision : undefined;
      const committed = await commitSettings(section, draftId, draftRevision);
      return committed.ok
        ? outcome("completed", "ok", committed.summary, { ...committed })
        : outcome(
            "rejected",
            (committed.code ?? "internal_error") as ReceiptCode,
            committed.summary,
            { ...committed },
          );
    }
    case "settings.discard": {
      const section = String(action.args.section ?? "");
      const draftId = typeof action.args.draftId === "string" ? action.args.draftId : undefined;
      const discarded = discardSettings(section, draftId);
      return discarded.ok
        ? outcome("completed", "ok", discarded.summary, { ...discarded })
        : outcome("rejected", discarded.code ?? "not_found", discarded.summary, { ...discarded });
    }
    case "settings.activate": {
      const section = String(action.args.section ?? "");
      if (section !== "llm_profile") {
        return outcome(
          "rejected",
          "unsupported",
          `只有 llm_profile 支持全局激活，收到 ${section}`,
        );
      }
      // Agent 不能重启承载自己的 sidecar：判定「这一轮是否已经结束」和真正执行之间
      // 没有任何原子性，而执行者本身就跑在被重启的进程里。一律交回用户，
      // 且明确说明配置已保存、只差激活——不要让它宣称已切换。
      if (action.origin === "user_delegated" || action.origin === "agent") {
        return outcome(
          "needs_user",
          "busy",
          "全局激活会重启 sidecar 并中断当前对话；配置已保存，请用户在设置页点「激活」完成切换",
        );
      }
      const activated = await activateLlmProfile();
      return activated.ok
        ? outcome("completed", "ok", activated.summary, { ...activated })
        : outcome(
            "needs_user",
            (activated.code ?? "internal_error") as ReceiptCode,
            activated.summary,
            { ...activated },
          );
    }
    case "settings.open_tab": {
      const tab = String(action.args.tab ?? "");
      if (wouldLeaveWorkspace("settings") && dirtyBlocksNavigation()) {
        return outcome(
          "needs_user",
          "dirty_document",
          "unsaved file changes must be saved or discarded first",
        );
      }
      useUiStore.getState().setSettingsTab(tab);
      await useUiStore.getState().setView("settings");
      return outcome("completed", "ok", `opened settings tab ${tab}`, { tab });
    }
    default:
      return outcome("rejected", "policy_denied", "action type is not registered");
  }
}

export function currentUiSnapshot() {
  const ui = useUiStore.getState();
  const files = useFileStore.getState();
  return {
    bridgeConnected: true,
    view: ui.view,
    currentFile: files.current?.relativePath ?? null,
    workspaceProjectId: files.projectId,
    pendingUnsavedDecision: Boolean(files.pendingLeave) || files.dirty,
    settingsTab: ui.settingsTab,
    // 这三项让模型看得见「现在停在哪」：项目、项目页标签、Gallery 分区原先
    // 都不在快照里，导致导航类动作只能盲发、也无法核对结果。
    activeProjectId: ui.activeProjectId,
    activeProjectTab: ui.activeProjectTab,
    gallerySection: ui.gallerySection,
  };
}

async function acknowledge(actionId: string, result: ActionOutcome): Promise<void> {
  await api.ackAppAction({
    actionId,
    status: result.status,
    code: result.code,
    summary: result.summary,
    result: result.result,
  });
}

async function handleAction(raw: unknown, seen: Set<string>): Promise<void> {
  const action = parseAppAction(raw);
  if (seen.has(action.id)) return;
  seen.add(action.id);
  const result = await executeAppAction(action);
  await acknowledge(action.id, result);
}

export function startAppActionBridge(): () => void {
  if (!("__TAURI_INTERNALS__" in window)) {
    return () => {};
  }

  let stopped = false;
  const seen = new Set<string>();
  const unsubs = [
    useUiStore.subscribe(() => {
      void api.reportAppUiState(currentUiSnapshot()).catch(() => undefined);
    }),
    useFileStore.subscribe(() => {
      void api.reportAppUiState(currentUiSnapshot()).catch(() => undefined);
    }),
  ];

  // 每次加载都是新实例身份：旧实例的动作不会被新实例接管执行。
  const uiInstanceId =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `ui-${Date.now()}-${Math.random().toString(16).slice(2)}`;

  void api.reportAppUiState(currentUiSnapshot()).catch(() => undefined);
  // 登记"本 UI 能解析什么"。未登记时 Host 只分发 v1，v2 动作在入队前被拒。
  void Promise.resolve(
    api.registerAppUiCapabilities?.({
      supportedSchemaVersions: [1, 2],
      supportedActions: SUPPORTED_ACTIONS,
      uiInstanceId,
    }),
  ).catch(() => undefined);

  void api
    .listPendingAppActions()
    .then(async (pending) => {
      for (const action of pending) {
        if (stopped) return;
        // 单条坏记录只跳过并上报，不能截断整批恢复（设计 6.1）。
        try {
          const parsed = parseAppAction(action);
          if (seen.has(parsed.id)) continue;
          if (parsed.actionType === "voice.speak_text") {
            seen.add(parsed.id);
            await acknowledge(parsed.id, outcome("expired", "stale_context", "speech is not replayed after UI reload", { playback_completed: false }));
            continue;
          }
          await handleAction(action, seen);
        } catch (error) {
          console.warn("[app-action] restore item skipped", error);
        }
      }
    })
    .catch(() => undefined);

  let unlisten: (() => void) | undefined;
  void import("@tauri-apps/api/event").then(({ listen }) => {
    if (stopped) return;
    void listen<AppAction>("tlb:app-action", (event) => {
      if (!stopped) void handleAction(event.payload, seen);
    }).then((fn) => {
      if (stopped) fn();
      else unlisten = fn;
    });
  });

  return () => {
    stopped = true;
    unlisten?.();
    unsubs.forEach((unsub) => unsub());
  };
}
