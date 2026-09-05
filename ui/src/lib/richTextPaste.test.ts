import { describe, expect, it, vi } from "vitest";
import { pasteMarkdownAtSelection } from "./richTextPaste";

describe("pasteMarkdownAtSelection", () => {
  it("delegates to BlockNote's selection-aware paste transaction", () => {
    const pasteMarkdown = vi.fn();

    pasteMarkdownAtSelection({ pasteMarkdown }, "**替换选中的文字**");

    expect(pasteMarkdown).toHaveBeenCalledOnce();
    expect(pasteMarkdown).toHaveBeenCalledWith("**替换选中的文字**");
  });
});
