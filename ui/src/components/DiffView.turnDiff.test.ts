import { beforeEach, describe, expect, it } from "vitest";
import { useI18n } from "../i18n";
import { buildTurnDiffText } from "./agent/DiffView";

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
});
import type { FileDisplay } from "./agent/types";

function file(over: Partial<FileDisplay> = {}): FileDisplay {
  return {
    path: "ui/src/a.ts",
    added: 2,
    removed: 1,
    hunks: [
      {
        header: "@@ -3,3 +3,4 @@",
        lines: [
          { kind: "context", text: "const a = 1;", old_no: 3, new_no: 3 },
          { kind: "del", text: "const b = 2;", old_no: 4, new_no: null },
          { kind: "add", text: "const b = 3;", old_no: null, new_no: 4 },
          { kind: "add", text: "const c = 4;", old_no: null, new_no: 5 },
        ],
      },
    ],
    truncated: false,
    omitted_hunks: 0,
    omitted_lines: 0,
    full_cover: true,
    ...over,
  };
}

describe("buildTurnDiffText", () => {
  it("splits a hunk into the old side and the new side", () => {
    const text = buildTurnDiffText(file());
    expect(text).not.toBeNull();
    expect(text?.original?.split("\n")).toEqual([
      "@@ -3,3 +3,4 @@",
      "const a = 1;",
      "const b = 2;",
    ]);
    expect(text?.modified?.split("\n")).toEqual([
      "@@ -3,3 +3,4 @@",
      "const a = 1;",
      "const b = 3;",
      "const c = 4;",
    ]);
    // 两栏必须真的不一样，否则又是一次「两边相同」
    expect(text?.original).not.toBe(text?.modified);
  });

  it("keeps multiple hunks in order", () => {
    const text = buildTurnDiffText(
      file({
        hunks: [
          {
            header: "@@ -1 +1 @@",
            lines: [{ kind: "add", text: "第一处", old_no: null, new_no: 1 }],
          },
          {
            header: "@@ -9 +9 @@",
            lines: [{ kind: "del", text: "第二处", old_no: 9, new_no: null }],
          },
        ],
      }),
    );
    expect(text?.original?.split("\n")).toEqual(["@@ -1 +1 @@", "@@ -9 +9 @@", "第二处"]);
    expect(text?.modified?.split("\n")).toEqual(["@@ -1 +1 @@", "第一处", "@@ -9 +9 @@"]);
  });

  it("marks truncated or partially omitted hunks", () => {
    const text = buildTurnDiffText(
      file({ truncated: true, omitted_hunks: 2, omitted_lines: 30 }),
    );
    expect(text?.original).toContain("另有 2 个 hunk 未包含");
    expect(text?.original).toContain("内容已截断");
    expect(text?.modified).toContain("内容已截断");
  });

  it("returns null when there is nothing to compare", () => {
    expect(buildTurnDiffText(null)).toBeNull();
    expect(buildTurnDiffText(undefined)).toBeNull();
    expect(buildTurnDiffText(file({ hunks: [] }))).toBeNull();
  });
});
