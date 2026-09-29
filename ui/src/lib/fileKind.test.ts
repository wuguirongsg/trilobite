import { describe, expect, it } from "vitest";
import {
  classifyWorkspaceFile,
  isMarkdownFile,
  monacoLanguage,
  resolveWorkspaceMarkdownPath,
  workspaceErrorKind,
} from "./fileKind";

describe("classifyWorkspaceFile", () => {
  it("maps extensions to text, image, or external", () => {
    expect(classifyWorkspaceFile("n.md")).toBe("text");
    expect(classifyWorkspaceFile("src/App.tsx")).toBe("text");
    expect(classifyWorkspaceFile(".gitignore")).toBe("text");
    expect(classifyWorkspaceFile("pic.PNG")).toBe("image");
    expect(classifyWorkspaceFile("deck.pptx")).toBe("external");
    expect(classifyWorkspaceFile("report.pdf")).toBe("external");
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
