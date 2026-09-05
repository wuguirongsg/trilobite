export interface EditorSessionIdentity {
  noteId: string;
  tabId: string | null;
  loadVersion: number;
}

/**
 * 判断异步编辑器任务是否仍属于当前挂载的文档。
 *
 * active tab 为 null 时仍视为当前会话：WorkspaceHome 只是覆盖编辑器，
 * 不会卸载或替换当前文档，此时已有的自动保存仍应完成。
 */
export function isEditorSessionCurrent(
  started: EditorSessionIdentity,
  current: EditorSessionIdentity,
): boolean {
  return (
    started.noteId === current.noteId &&
    started.loadVersion === current.loadVersion &&
    (current.tabId === started.tabId || current.tabId === null)
  );
}
