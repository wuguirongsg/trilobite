import { describe, expect, it, beforeAll } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ArtifactPanel, collectFileChanges } from "./ArtifactPanel";
import { useI18n } from "../../i18n";
import type { FileDisplay, StreamBlock } from "./types";

beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

function file(path: string, over: Partial<FileDisplay> = {}): FileDisplay {
  return {
    path,
    added: 3,
    removed: 1,
    hunks: [
      {
        header: "@@ -1 +1 @@",
        lines: [{ kind: "add", text: "新的一行", old_no: null, new_no: 1 }],
      },
    ],
    truncated: false,
    omitted_hunks: 0,
    omitted_lines: 0,
    full_cover: false,
    ...over,
  };
}

function writeBlock(files: FileDisplay[], name = "edit_file"): StreamBlock {
  return {
    type: "tool",
    tool: { name, input: {}, output: "ok", status: "done", display: { files } },
  };
}

describe("collectFileChanges", () => {
  it("collects changed files in first-seen order", () => {
    const changes = collectFileChanges([
      writeBlock([file("a.ts"), file("b.ts")]),
      writeBlock([file("c.ts")]),
    ]);
    expect(changes.map((change) => change.path)).toEqual(["a.ts", "b.ts", "c.ts"]);
    expect(changes.every((change) => change.writes === 1)).toBe(true);
  });

  it("merges repeated writes to the same file", () => {
    const changes = collectFileChanges([
      writeBlock([file("a.ts", { added: 2, removed: 1, created: true })]),
      writeBlock([file("a.ts", { added: 5, removed: 4 })]),
    ]);
    expect(changes).toHaveLength(1);
    expect(changes[0].added).toBe(7);
    expect(changes[0].removed).toBe(5);
    expect(changes[0].writes).toBe(2);
    // created 以首次写入为准：文件是这一轮新建的，后续编辑不改变这个事实。
    expect(changes[0].created).toBe(true);
  });

  it("ignores blocks without file displays and empty paths", () => {
    const changes = collectFileChanges([
      { type: "thought", text: "先看目录" },
      { type: "tool", tool: { name: "web_search", input: {}, output: "ok", status: "done" } },
      writeBlock([file("")]),
    ]);
    expect(changes).toEqual([]);
  });
});

describe("ArtifactPanel", () => {
  it("renders the file count, totals, created badge and per-file stat", () => {
    const html = renderToStaticMarkup(
      <ArtifactPanel
        changes={collectFileChanges([
          writeBlock([file("ui/src/a.ts", { added: 41, removed: 0, created: true })]),
          writeBlock([file("docs/b.md", { added: 2, removed: 3 })]),
        ])}
      />,
    );
    expect(html).toContain("本轮改动 2 个文件");
    expect(html).toContain("ui/src/a.ts");
    expect(html).toContain("新建");
    expect(html).toContain("+41");
    expect(html).toContain("+43");
    expect(html).toContain("-3");
    expect(html).not.toContain("再显示");
  });

  it("lists at most four files and offers the rest", () => {
    const files = ["f1", "f2", "f3", "f4", "f5", "f6"].map((name) => file(`src/${name}.ts`));
    const html = renderToStaticMarkup(<ArtifactPanel changes={collectFileChanges([writeBlock(files)])} />);
    expect(html).toContain("src/f4.ts");
    expect(html).not.toContain("src/f5.ts");
    expect(html).toContain("再显示 2 个文件");
  });

  it("marks files written more than once in this turn", () => {
    const html = renderToStaticMarkup(
      <ArtifactPanel
        changes={collectFileChanges([
          writeBlock([file("a.ts")]),
          writeBlock([file("a.ts")]),
        ])}
      />,
    );
    expect(html).toContain("写入 2 次");
  });

  it("renders nothing without changes", () => {
    expect(renderToStaticMarkup(<ArtifactPanel changes={[]} />)).toBe("");
  });
});
