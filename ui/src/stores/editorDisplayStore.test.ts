import { describe, expect, it } from "vitest";
import {
  loadEditorDisplayMode,
  saveEditorDisplayMode,
  type EditorDisplayMode,
} from "./editorDisplayStore";

function memoryStorage(initial?: string) {
  let value = initial ?? null;
  return {
    getItem: () => value,
    setItem: (_key: string, next: string) => {
      value = next;
    },
    value: () => value,
  };
}

describe("editor display mode persistence", () => {
  it("defaults invalid and missing values to normal", () => {
    expect(loadEditorDisplayMode(memoryStorage())).toBe("normal");
    expect(loadEditorDisplayMode(memoryStorage("sepia"))).toBe("normal");
  });

  it("loads and saves the color e-ink mode", () => {
    const storage = memoryStorage("color-eink");
    expect(loadEditorDisplayMode(storage)).toBe("color-eink");

    const next: EditorDisplayMode = "normal";
    saveEditorDisplayMode(next, storage);
    expect(storage.value()).toBe("normal");
  });
});
