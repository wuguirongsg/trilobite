import { describe, expect, it } from "vitest";
import { nextEntryName } from "./entryName";

describe("nextEntryName (REQ-131)", () => {
  it("keeps the base name when nothing collides", () => {
    expect(nextEntryName([], "未命名.md")).toBe("未命名.md");
    expect(nextEntryName(["docs", "a.md"], "新建文件夹")).toBe("新建文件夹");
  });

  it("appends an increasing index before the extension", () => {
    expect(nextEntryName(["未命名.md"], "未命名.md")).toBe("未命名 2.md");
    expect(nextEntryName(["未命名.md", "未命名 2.md"], "未命名.md")).toBe("未命名 3.md");
  });

  it("handles names without an extension", () => {
    expect(nextEntryName(["新建文件夹"], "新建文件夹")).toBe("新建文件夹 2");
  });

  it("treats a leading dot as part of the stem", () => {
    expect(nextEntryName([".gitignore"], ".gitignore")).toBe(".gitignore 2");
  });
});
