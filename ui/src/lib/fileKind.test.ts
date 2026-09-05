import { describe, expect, it } from "vitest";
import {
  classifyWorkspaceFile,
  monacoLanguage,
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

describe("workspaceErrorKind", () => {
  it("recognizes rust error strings", () => {
    expect(workspaceErrorKind("too large")).toBe("too_large");
    expect(workspaceErrorKind("not utf-8")).toBe("not_utf8");
    expect(workspaceErrorKind("not found")).toBe("other");
  });
});
