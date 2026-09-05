import { describe, expect, it } from "vitest";
import { isEditorSessionCurrent, type EditorSessionIdentity } from "./editorSession";

const started: EditorSessionIdentity = {
  noteId: "note-a",
  tabId: "note-a",
  loadVersion: 3,
};

describe("isEditorSessionCurrent", () => {
  it("accepts an unchanged editor session", () => {
    expect(isEditorSessionCurrent(started, started)).toBe(true);
  });

  it("allows WorkspaceHome to hide the active tab without replacing the document", () => {
    expect(isEditorSessionCurrent(started, { ...started, tabId: null })).toBe(true);
  });

  it("rejects a different active tab", () => {
    expect(isEditorSessionCurrent(started, { ...started, tabId: "note-b" })).toBe(false);
  });

  it("rejects a different note", () => {
    expect(isEditorSessionCurrent(started, { ...started, noteId: "note-b" })).toBe(false);
  });

  it("rejects a newer load of the same note", () => {
    expect(isEditorSessionCurrent(started, { ...started, loadVersion: 4 })).toBe(false);
  });
});
