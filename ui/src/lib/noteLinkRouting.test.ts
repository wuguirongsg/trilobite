import { describe, expect, it, vi } from "vitest";
import { findNoteByHref, isLikelyNoteHref, routeNoteLink } from "./noteLinkRouting";
import type { NoteMetadata } from "../types";

const notes: NoteMetadata[] = [
  {
    id: "THE-GAME-OF-LOGIC/The-Game-of-Logic-Chapter-I-New-Lamps-for-Old.md",
    path: "THE-GAME-OF-LOGIC/The-Game-of-Logic-Chapter-I-New-Lamps-for-Old.md",
    title: "Chapter I: New Lamps for Old",
    tags: [],
    updated_at: "2026-06-26T00:00:00.000Z",
  },
  {
    id: "AI研究/中文 笔记.md",
    path: "AI研究/中文 笔记.md",
    title: "中文 笔记",
    tags: [],
    updated_at: "2026-06-26T00:00:00.000Z",
  },
];

describe("findNoteByHref", () => {
  it("matches markdown file links by filename", () => {
    expect(findNoteByHref("The-Game-of-Logic-Chapter-I-New-Lamps-for-Old.md", notes)?.id)
      .toBe(notes[0].id);
  });

  it("matches links without .md extension by filename stem", () => {
    expect(findNoteByHref("./The-Game-of-Logic-Chapter-I-New-Lamps-for-Old", notes)?.id)
      .toBe(notes[0].id);
  });

  it("matches encoded links and nested paths", () => {
    expect(findNoteByHref("AI%E7%A0%94%E7%A9%B6/%E4%B8%AD%E6%96%87%20%E7%AC%94%E8%AE%B0.md", notes)?.id)
      .toBe(notes[1].id);
  });

  it("matches internal wiki-link URLs by title", () => {
    expect(findNoteByHref("https://inknote.local/%E4%B8%AD%E6%96%87%20%E7%AC%94%E8%AE%B0", notes)?.id)
      .toBe(notes[1].id);
    expect(isLikelyNoteHref("https://inknote.local/%E6%9C%AA%E8%A7%A3%E6%9E%90")).toBe(true);
  });

  it("matches localhost or tauri absolute URLs by pathname", () => {
    expect(findNoteByHref("http://localhost:1420/THE-GAME-OF-LOGIC/The-Game-of-Logic-Chapter-I-New-Lamps-for-Old.md", notes)?.id)
      .toBe(notes[0].id);
    expect(findNoteByHref("tauri://localhost/AI%E7%A0%94%E7%A9%B6/%E4%B8%AD%E6%96%87%20%E7%AC%94%E8%AE%B0", notes)?.id)
      .toBe(notes[1].id);
  });

  it("matches BlockNote-normalized bare filenames stored as URL hosts", () => {
    expect(findNoteByHref("https://The-Game-of-Logic-Chapter-I-New-Lamps-for-Old.md/", notes)?.id)
      .toBe(notes[0].id);
  });
});

describe("routeNoteLink", () => {
  it("opens a matched note and switches to workspace", () => {
    const openNote = vi.fn().mockResolvedValue(undefined);
    const setView = vi.fn();

    expect(routeNoteLink({
      href: "./The-Game-of-Logic-Chapter-I-New-Lamps-for-Old",
      notes,
      openNote,
      setView,
    })).toBe(true);

    expect(setView).toHaveBeenCalledWith("workspace");
    expect(openNote).toHaveBeenCalledWith(notes[0].id);
  });
});
