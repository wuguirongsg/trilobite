import { describe, expect, it } from "vitest";
import {
  classifyWorkspaceFile,
  isHtmlFile,
  isMarkdownFile,
  isVideoFile,
  monacoLanguage,
  resolveWorkspaceMarkdownPath,
  workspaceErrorKind,
} from "./fileKind";

describe("classifyWorkspaceFile", () => {
  it("maps extensions to text, image, document, or external", () => {
    expect(classifyWorkspaceFile("n.md")).toBe("text");
    expect(classifyWorkspaceFile("src/App.tsx")).toBe("text");
    expect(classifyWorkspaceFile(".gitignore")).toBe("text");
    expect(classifyWorkspaceFile("pic.PNG")).toBe("image");
    // REQ-83：OOXML 与 PDF 进入内嵌预览（document）。
    expect(classifyWorkspaceFile("deck.pptx")).toBe("document");
    expect(classifyWorkspaceFile("report.pdf")).toBe("document");
    expect(classifyWorkspaceFile("book.xlsx")).toBe("document");
    expect(classifyWorkspaceFile("memo.docx")).toBe("document");
    // 旧版二进制格式仍走外部打开（.ppt 渲染引擎带水印，需商业授权）。
    expect(classifyWorkspaceFile("legacy.ppt")).toBe("external");
    expect(classifyWorkspaceFile("archive.zip")).toBe("external");
  });

  it("classifies video files as video (REQ-340)", () => {
    expect(classifyWorkspaceFile("游戏的人.mp4")).toBe("video");
    expect(classifyWorkspaceFile("clips/demo.MOV")).toBe("video");
    expect(classifyWorkspaceFile("web/teaser.webm")).toBe("video");
    expect(classifyWorkspaceFile("old/tape.mkv")).toBe("video");
    expect(isVideoFile("a.mp4")).toBe(true);
    expect(isVideoFile("a.md")).toBe(false);
  });
});

describe("monacoLanguage", () => {
  it("maps known extensions and falls back to plaintext", () => {
    expect(monacoLanguage("a.ts")).toBe("typescript");
    expect(monacoLanguage("a.md")).toBe("markdown");
    expect(monacoLanguage("a.unknownext")).toBe("plaintext");
  });
});

describe("Markdown workspace paths", () => {
  it("identifies Markdown files", () => {
    expect(isMarkdownFile("guide.MD")).toBe(true);
    expect(isMarkdownFile("guide.txt")).toBe(false);
  });

  it("resolves relative references without allowing vault escapes", () => {
    expect(resolveWorkspaceMarkdownPath("docs/guide/readme.md", "images/app.png"))
      .toBe("docs/guide/images/app.png");
    expect(resolveWorkspaceMarkdownPath("docs/guide/readme.md", "../shared/logo.svg"))
      .toBe("docs/shared/logo.svg");
    expect(resolveWorkspaceMarkdownPath("readme.md", "../secret.png")).toBeNull();
    expect(resolveWorkspaceMarkdownPath("docs/readme.md", "https://example.com/a.png")).toBeNull();
  });
});

describe("workspaceErrorKind", () => {
  it("recognizes rust error strings", () => {
    expect(workspaceErrorKind("too large")).toBe("too_large");
    expect(workspaceErrorKind("not utf-8")).toBe("not_utf8");
    expect(workspaceErrorKind("not found")).toBe("other");
  });
});

describe("isHtmlFile", () => {
  it("detects .html/.htm case-insensitively and keeps them editable text", () => {
    expect(isHtmlFile("pages/index.html")).toBe(true);
    expect(isHtmlFile("PAGE.HTML")).toBe(true);
    expect(isHtmlFile("legacy.htm")).toBe(true);
    expect(isHtmlFile("notes.md")).toBe(false);
    expect(isHtmlFile("app.tsx")).toBe(false);
    // HTML 仍是 text 类型：进入源码编辑器，附加 HTML 预览（REQ-209）。
    expect(classifyWorkspaceFile("pages/index.html")).toBe("text");
  });
});
