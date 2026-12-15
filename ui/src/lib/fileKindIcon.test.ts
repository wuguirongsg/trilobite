import { describe, expect, it } from "vitest";
import { materialFileIcon, materialFolderIcon } from "./fileKindIcon";

describe("materialFileIcon", () => {
  it("maps common files and extensions", () => {
    expect(materialFileIcon("App.tsx")).toBe("react_ts");
    expect(materialFileIcon("main.ts")).toBe("typescript");
    expect(materialFileIcon("package.json")).toBe("npm");
    expect(materialFileIcon("notes.md")).toBe("markdown");
    expect(materialFileIcon("weird.unknownext")).toBe("file");
    expect(materialFileIcon("游戏的人.mp4")).toBe("video");
    expect(materialFileIcon("clip.MOV")).toBe("video");
  });
});

describe("materialFolderIcon", () => {
  it("maps special folders and open state", () => {
    expect(materialFolderIcon("src", false)).toBe("folder-src");
    expect(materialFolderIcon("src", true)).toBe("folder-src-open");
    expect(materialFolderIcon("misc", true)).toBe("folder-open");
  });
});
