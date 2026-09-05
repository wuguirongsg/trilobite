import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Note } from "../types";

const apiMock = vi.hoisted(() => ({
  getNote: vi.fn(),
  saveNote: vi.fn(),
  listNotes: vi.fn(),
}));

vi.mock("../lib/tauri", () => ({ api: apiMock }));

import { useNoteStore } from "./noteStore";
import { useEditorRefStore } from "./editorRefStore";

const existingNote: Note = {
  id: "notes/existing.md",
  path: "/vault/notes/existing.md",
  front_matter: {
    title: "Existing",
    source_type: "manual",
    tags: [],
    auto_generated: false,
  },
  body: "Existing body",
  created_at: "2026-07-17T12:00:00Z",
  updated_at: "2026-07-17T12:00:00Z",
};

const otherNote: Note = {
  ...existingNote,
  id: "notes/other.md",
  path: "/vault/notes/other.md",
  front_matter: {
    ...existingNote.front_matter,
    title: "Other",
  },
  body: "Other body",
};

beforeEach(() => {
  vi.clearAllMocks();
  apiMock.listNotes.mockResolvedValue([]);
  useNoteStore.setState({
    notes: [],
    currentNote: null,
    noteTabs: [],
    activeNoteTabId: null,
    draftFolder: "",
    loading: false,
    saveStatus: "saved",
    saveError: false,
    workspaceHomeVisible: true,
    editorLoadVersion: 0,
  });
  useEditorRefStore.setState({ flushActiveDraft: null });
});

describe("editorLoadVersion", () => {
  it("increments when an existing note is opened, but not when it is saved", async () => {
    apiMock.getNote.mockResolvedValue({ ...existingNote, is_locked: false });
    apiMock.saveNote.mockResolvedValue({ ...existingNote, body: "Edited" });

    await useNoteStore.getState().openNote(existingNote.id);
    expect(useNoteStore.getState().editorLoadVersion).toBe(1);

    await useNoteStore.getState().saveNote(existingNote.front_matter, "Edited");
    expect(useNoteStore.getState().editorLoadVersion).toBe(1);
    // save_note previously omitted this field, which made Editor's load effect
    // run again after the first autosave and overwrite the cursor selection.
    expect(useNoteStore.getState().currentNote?.is_locked).toBe(false);
  });

  it("keeps the same load version when a draft receives its persistent id", async () => {
    await useNoteStore.getState().newNote("inbox");
    const draft = useNoteStore.getState().currentNote!;
    const saved: Note = {
      ...draft,
      id: "inbox/new-note.md",
      path: "/vault/inbox/new-note.md",
      body: "First edit",
    };
    apiMock.saveNote.mockResolvedValue(saved);

    expect(useNoteStore.getState().editorLoadVersion).toBe(1);
    await useNoteStore.getState().saveNote(draft.front_matter, "First edit");

    expect(useNoteStore.getState().currentNote?.id).toBe(saved.id);
    expect(useNoteStore.getState().editorLoadVersion).toBe(1);
  });

  it("migrates the active tab when saving the current note changes its id", async () => {
    const renamedNote: Note = {
      ...existingNote,
      id: "notes/existing-renamed.md",
      path: "/vault/notes/existing-renamed.md",
      front_matter: {
        ...existingNote.front_matter,
        title: "Existing renamed",
      },
    };
    apiMock.saveNote.mockResolvedValue(renamedNote);
    useNoteStore.setState({
      currentNote: existingNote,
      noteTabs: [
        {
          id: existingNote.id,
          noteId: existingNote.id,
          title: existingNote.front_matter.title,
          draft: false,
        },
      ],
      activeNoteTabId: existingNote.id,
      editorLoadVersion: 1,
    });

    await useNoteStore.getState().saveNote(
      renamedNote.front_matter,
      renamedNote.body,
      {
        noteId: existingNote.id,
        tabId: existingNote.id,
        draftFolder: "",
      },
    );

    const state = useNoteStore.getState();
    expect(state.activeNoteTabId).toBe(renamedNote.id);
    expect(state.currentNote?.id).toBe(renamedNote.id);
    expect(state.noteTabs).toEqual([
      expect.objectContaining({
        id: renamedNote.id,
        noteId: renamedNote.id,
        title: "Existing renamed",
      }),
    ]);
  });

  it("does not apply a stale save result to the newly active note tab", async () => {
    const savedExisting = {
      ...existingNote,
      front_matter: {
        ...existingNote.front_matter,
        title: "Existing edited",
      },
      body: "Existing edited body",
    };
    let resolveSave!: (note: Note) => void;
    apiMock.saveNote.mockReturnValue(new Promise<Note>((resolve) => {
      resolveSave = resolve;
    }));
    useNoteStore.setState({
      currentNote: existingNote,
      noteTabs: [
        {
          id: existingNote.id,
          noteId: existingNote.id,
          title: existingNote.front_matter.title,
          draft: false,
        },
        {
          id: otherNote.id,
          noteId: otherNote.id,
          title: otherNote.front_matter.title,
          draft: false,
        },
      ],
      activeNoteTabId: existingNote.id,
      editorLoadVersion: 1,
    });

    const pendingSave = useNoteStore.getState().saveNote(
      savedExisting.front_matter,
      savedExisting.body,
      {
        noteId: existingNote.id,
        tabId: existingNote.id,
        draftFolder: "",
      },
    );
    useNoteStore.setState({
      currentNote: otherNote,
      activeNoteTabId: otherNote.id,
      editorLoadVersion: 2,
      saveStatus: "saved",
    });
    resolveSave(savedExisting);
    await pendingSave;

    const state = useNoteStore.getState();
    expect(state.activeNoteTabId).toBe(otherNote.id);
    expect(state.currentNote?.id).toBe(otherNote.id);
    expect(state.currentNote?.front_matter.title).toBe("Other");
    expect(state.noteTabs).toEqual([
      expect.objectContaining({
        id: existingNote.id,
        title: "Existing edited",
      }),
      expect.objectContaining({
        id: otherNote.id,
        title: "Other",
      }),
    ]);
  });
});

describe("flushing the active draft before navigation", () => {
  // 编辑后快速切走再切回会丢内容的根因是：卸载时的落盘是异步且不等待的，
  // 快速切回时会在写入完成前就重新读盘。openNote/newNote/closeNoteTab/
  // showWorkspaceHome 现在都会先 await 这个挂载点，确保读到的是落盘后的内容。
  it("waits for the active draft to flush before opening a different note", async () => {
    let resolveFlush!: () => void;
    const flushActiveDraft = vi.fn().mockReturnValue(
      new Promise<void>((resolve) => {
        resolveFlush = resolve;
      }),
    );
    useEditorRefStore.setState({ flushActiveDraft });
    useNoteStore.setState({
      notes: [{
        id: existingNote.id,
        title: existingNote.front_matter.title,
        path: existingNote.path,
        tags: [],
        updated_at: existingNote.updated_at,
      }],
      currentNote: otherNote,
      activeNoteTabId: otherNote.id,
    });
    apiMock.getNote.mockResolvedValue({ ...existingNote, is_locked: false });

    const opening = useNoteStore.getState().openNote(existingNote.id);

    expect(flushActiveDraft).toHaveBeenCalledTimes(1);
    // Flush hasn't resolved yet: navigation must not have happened.
    expect(useNoteStore.getState().currentNote?.id).toBe(otherNote.id);
    expect(apiMock.getNote).not.toHaveBeenCalled();

    resolveFlush();
    await opening;

    expect(apiMock.getNote).toHaveBeenCalledWith(existingNote.id);
    expect(useNoteStore.getState().currentNote?.id).toBe(existingNote.id);
  });

  it("does not flush when reopening the note that is already active", async () => {
    const flushActiveDraft = vi.fn().mockResolvedValue(undefined);
    useEditorRefStore.setState({ flushActiveDraft });
    useNoteStore.setState({
      currentNote: existingNote,
      activeNoteTabId: existingNote.id,
    });

    await useNoteStore.getState().openNote(existingNote.id);

    expect(flushActiveDraft).not.toHaveBeenCalled();
  });

  it("waits for the active draft to flush before creating a new note", async () => {
    let resolveFlush!: () => void;
    const flushActiveDraft = vi.fn().mockReturnValue(
      new Promise<void>((resolve) => {
        resolveFlush = resolve;
      }),
    );
    useEditorRefStore.setState({ flushActiveDraft });

    const creating = useNoteStore.getState().newNote("inbox");

    expect(flushActiveDraft).toHaveBeenCalledTimes(1);
    expect(useNoteStore.getState().currentNote).toBeNull();

    resolveFlush();
    await creating;

    expect(useNoteStore.getState().currentNote?.id).toBe("");
    expect(useNoteStore.getState().noteTabs).toHaveLength(1);
  });

  it("flushes before closing the active tab, but not a background tab", async () => {
    const flushActiveDraft = vi.fn().mockResolvedValue(undefined);
    useEditorRefStore.setState({ flushActiveDraft });
    useNoteStore.setState({
      currentNote: existingNote,
      noteTabs: [
        { id: existingNote.id, noteId: existingNote.id, title: existingNote.front_matter.title, draft: false },
        { id: otherNote.id, noteId: otherNote.id, title: otherNote.front_matter.title, draft: false },
      ],
      activeNoteTabId: existingNote.id,
    });

    await useNoteStore.getState().closeNoteTab(otherNote.id);
    expect(flushActiveDraft).not.toHaveBeenCalled();

    await useNoteStore.getState().closeNoteTab(existingNote.id);
    expect(flushActiveDraft).toHaveBeenCalledTimes(1);
  });

  it("flushes before hiding the editor behind the workspace home", async () => {
    const flushActiveDraft = vi.fn().mockResolvedValue(undefined);
    useEditorRefStore.setState({ flushActiveDraft });

    await useNoteStore.getState().showWorkspaceHome();

    expect(flushActiveDraft).toHaveBeenCalledTimes(1);
    expect(useNoteStore.getState().workspaceHomeVisible).toBe(true);
  });
});

describe("markUnsaved", () => {
  // 编辑器每次改动都同步调用它：按钮不能等 1 秒防抖计时器触发才从
  // "已保存" 变成"未保存"，否则用户改完字看到的仍是上一次的保存状态。
  it("flips saved to unsaved immediately", () => {
    useNoteStore.setState({ saveStatus: "saved", saveError: false });

    useNoteStore.getState().markUnsaved();

    expect(useNoteStore.getState().saveStatus).toBe("unsaved");
  });

  it("clears a previous save error once the user edits again", () => {
    useNoteStore.setState({ saveStatus: "unsaved", saveError: true });

    useNoteStore.getState().markUnsaved();

    expect(useNoteStore.getState().saveError).toBe(false);
  });

  it("marks unsaved even while a previous save is still in flight", () => {
    useNoteStore.setState({ saveStatus: "saving", saveError: false });

    useNoteStore.getState().markUnsaved();

    // 保存请求发出后触发的内容才是最新的：不能让即将完成的旧保存把状态
    // 误标成"已保存"，所以即使当前正在保存也要立即标记未保存。
    expect(useNoteStore.getState().saveStatus).toBe("unsaved");
  });
});
