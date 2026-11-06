import { api } from "./tauri";
import {
  parseAppAction,
  type ActionStatus,
  type AppAction,
  type ReceiptCode,
} from "./appControl";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";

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
]);

function outcome(
  status: ActionOutcome["status"],
  code: ReceiptCode,
  summary: string,
  result?: Record<string, unknown>,
): ActionOutcome {
  return { status, code, summary, result };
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

  void api.reportAppUiState(currentUiSnapshot()).catch(() => undefined);
  void api
    .listPendingAppActions()
    .then(async (pending) => {
      for (const action of pending) {
        if (stopped) return;
        const parsed = parseAppAction(action);
        if (seen.has(parsed.id)) continue;
        if (parsed.actionType === "voice.speak_text") {
          seen.add(parsed.id);
          await acknowledge(parsed.id, outcome("expired", "stale_context", "speech is not replayed after UI reload", { playback_completed: false }));
          continue;
        }
        await handleAction(action, seen);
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
