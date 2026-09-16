import { describe, expect, it } from "vitest";
import {
  devLogListParams,
  isOpenableRef,
  normalizeCompletion,
  parseAcceptanceCriteria,
  uncoveredCriteria,
} from "./taskCompletion";

describe("normalizeCompletion", () => {
  it("keeps known completion states", () => {
    expect(normalizeCompletion("open")).toBe("open");
    expect(normalizeCompletion("submitted")).toBe("submitted");
    expect(normalizeCompletion("verified")).toBe("verified");
  });

  it("falls back to open for unknown or missing values", () => {
    expect(normalizeCompletion("done")).toBe("open");
    expect(normalizeCompletion(null)).toBe("open");
    expect(normalizeCompletion(undefined)).toBe("open");
    expect(normalizeCompletion("")).toBe("open");
  });
});

describe("parseAcceptanceCriteria", () => {
  it("strips bullet, numbered and checkbox prefixes", () => {
    const raw = [
      "- 第一条验收",
      "* 第二条验收",
      "1. 第三条验收",
      "2) 第四条验收",
      "[ ] 第五条验收",
      "[x] 第六条验收",
    ].join("\n");
    expect(parseAcceptanceCriteria(raw)).toEqual([
      "第一条验收",
      "第二条验收",
      "第三条验收",
      "第四条验收",
      "第五条验收",
      "第六条验收",
    ]);
  });

  it("returns empty list for blank input", () => {
    expect(parseAcceptanceCriteria("")).toEqual([]);
    expect(parseAcceptanceCriteria(null)).toEqual([]);
    expect(parseAcceptanceCriteria("   \n  ")).toEqual([]);
  });
});

describe("uncoveredCriteria", () => {
  const acceptance = "- 登录可成功\n- 错误有提示\n- 支持退出";

  it("lists criteria not covered by a checked checklist item", () => {
    const checklist = [
      { text: "登录可成功", done: true },
      { text: "错误有提示", done: false },
    ];
    // 已勾选的第一条被覆盖；第二条未勾选仍算未覆盖；第三条完全没进清单。
    expect(uncoveredCriteria(acceptance, checklist)).toEqual(["错误有提示", "支持退出"]);
  });

  it("matches case-insensitively and ignores surrounding whitespace", () => {
    const checklist = [{ text: "  登录可成功 ", done: true }];
    expect(uncoveredCriteria(acceptance, checklist)).toEqual(["错误有提示", "支持退出"]);
  });

  it("returns empty when there is no acceptance criteria", () => {
    expect(uncoveredCriteria(null, [{ text: "任意", done: true }])).toEqual([]);
    expect(uncoveredCriteria("", [])).toEqual([]);
  });

  it("treats all criteria as uncovered when checklist is empty", () => {
    expect(uncoveredCriteria(acceptance, [])).toEqual([
      "登录可成功",
      "错误有提示",
      "支持退出",
    ]);
  });
});

describe("isOpenableRef", () => {
  it("accepts workspace file paths", () => {
    expect(isOpenableRef("src/App.tsx")).toBe(true);
    expect(isOpenableRef("docs/design/2026-09-15.md")).toBe(true);
    expect(isOpenableRef("README.md")).toBe(true);
  });

  it("rejects semantic refs carrying a namespace prefix", () => {
    expect(isOpenableRef("task:abc")).toBe(false);
    expect(isOpenableRef("run:xyz")).toBe(false);
  });

  it("rejects empty or extensionless non-path strings", () => {
    expect(isOpenableRef("")).toBe(false);
    expect(isOpenableRef("justaword")).toBe(false);
  });
});

describe("devLogListParams", () => {
  it("primary excludes run_summary and does not pin a kind", () => {
    expect(devLogListParams("primary")).toEqual({ excludeKind: "run_summary" });
  });

  it("all means literal everything", () => {
    expect(devLogListParams("all")).toEqual({});
  });

  it("explicit type pins kind without exclusion", () => {
    expect(devLogListParams("decision")).toEqual({ kind: "decision" });
    expect(devLogListParams("run_summary")).toEqual({ kind: "run_summary" });
  });
});
