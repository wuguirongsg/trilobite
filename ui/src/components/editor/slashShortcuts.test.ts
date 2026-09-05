import { describe, it, expect } from "vitest";
import {
  attachShortcuts,
  formatShortcutBadges,
} from "./slashShortcuts";

describe("attachShortcuts", () => {
  it("attaches md+slash for Heading 1 / 一级标题", () => {
    const [a] = attachShortcuts([{ title: "一级标题", aliases: ["h1"] }]);
    expect(a.shortcuts).toEqual({ md: "#", slash: "/h1" });
    const [b] = attachShortcuts([{ title: "Heading 1", aliases: ["h1"] }]);
    expect(b.shortcuts).toEqual({ md: "#", slash: "/h1" });
  });

  it("attaches slash-only for mermaid via alias", () => {
    const [a] = attachShortcuts([{ title: "Mermaid", aliases: ["mermaid"] }]);
    expect(a.shortcuts).toEqual({ slash: "/mermaid" });
  });

  it("attaches toggle list without md", () => {
    const [a] = attachShortcuts([
      { title: "可折叠列表", aliases: ["折叠列表"] },
    ]);
    expect(a.shortcuts).toEqual({ slash: "/toggle" });
  });

  it("leaves unknown items without shortcuts", () => {
    const [a] = attachShortcuts([{ title: "Unknown Widget" }]);
    expect(a.shortcuts).toBeUndefined();
  });
});

describe("formatShortcutBadges", () => {
  it("joins with middle dot", () => {
    expect(formatShortcutBadges({ md: "#", slash: "/h1" })).toBe("# · /h1");
    expect(formatShortcutBadges({ slash: "/mermaid" })).toBe("/mermaid");
    expect(formatShortcutBadges(undefined)).toBeNull();
  });
});
