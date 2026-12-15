import { describe, expect, it } from "vitest";
import { parseVideoPayload, splitVideoBlocks } from "./videoBlocks";

describe("parseVideoPayload", () => {
  it("reads src/caption/width/height from the JSON payload", () => {
    expect(
      parseVideoPayload('{"src":"video/demo/video.mp4","width":1024,"height":768,"caption":"演示"}'),
    ).toEqual({ src: "video/demo/video.mp4", caption: "演示", width: 1024, height: 768 });
  });

  it("drops non-numeric dimensions and rejects payloads without src", () => {
    expect(parseVideoPayload('{"src":"a.mp4","width":"big"}')).toEqual({
      src: "a.mp4",
      caption: undefined,
      width: undefined,
      height: undefined,
    });
    expect(parseVideoPayload('{"caption":"没有 src"}')).toBeNull();
    expect(parseVideoPayload("not json")).toBeNull();
  });
});

describe("splitVideoBlocks", () => {
  it("extracts :::video blocks between markdown chunks", () => {
    const blocks = splitVideoBlocks(
      [
        "# 演示",
        ":::video",
        '{"src":"video/demo/video.mp4","caption":"程序化视频"}',
        ":::",
        "渲染完成后即可播放。",
      ].join("\n"),
    );

    expect(blocks).toEqual([
      { kind: "md", text: "# 演示" },
      { kind: "video", src: "video/demo/video.mp4", caption: "程序化视频", width: undefined, height: undefined },
      { kind: "md", text: "渲染完成后即可播放。" },
    ]);
  });

  it("keeps the whole text as markdown when there is no video block", () => {
    expect(splitVideoBlocks("普通笔记\n\n- 列表")).toEqual([
      { kind: "md", text: "普通笔记\n\n- 列表" },
    ]);
  });

  it("keeps an unclosed or malformed block as markdown", () => {
    expect(splitVideoBlocks(':::video\n{"src":"a.mp4"}')).toEqual([
      { kind: "md", text: ':::video\n{"src":"a.mp4"}' },
    ]);
    expect(splitVideoBlocks(":::video\nnope\n:::")).toEqual([
      { kind: "md", text: ":::video\nnope\n:::" },
    ]);
  });
});
