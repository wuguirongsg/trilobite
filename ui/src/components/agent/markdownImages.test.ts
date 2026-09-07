import { describe, expect, it } from "vitest";
import {
  applyResolvedImageSrcs,
  collectLocalImageSrcs,
  normalizeChatImageSrc,
} from "./markdownImages";

describe("chat markdown image srcs", () => {
  it("collects logical .inknote assets instead of treating them as vault-relative files", () => {
    const html =
      '<p><img src=".inknote/assets/2026/09/plot.png" alt="图"></p>' +
      '<p><img src="../../.inknote/assets/2026/09/plot.png" alt="图2"></p>' +
      '<p><img src="https://example.com/a.png" alt="remote"></p>';

    expect(collectLocalImageSrcs(html)).toEqual([
      ".inknote/assets/2026/09/plot.png",
      "../../.inknote/assets/2026/09/plot.png",
    ]);
  });

  it("normalizes parent-directory prefixes before host resolution", () => {
    expect(normalizeChatImageSrc("../../.inknote/assets/2026/09/plot.png")).toBe(
      ".inknote/assets/2026/09/plot.png",
    );
  });

  it("rewrites local img srcs with resolved asset URLs", () => {
    const html = '<img src=".inknote/assets/2026/09/plot.png" alt="图">';
    const rewritten = applyResolvedImageSrcs(
      html,
      new Map([
        [
          ".inknote/assets/2026/09/plot.png",
          "asset://localhost/%2FUsers%2Fme%2F.trilobite%2Fprojects%2Fp%2Fassets%2Fplot.png",
        ],
      ]),
    );
    expect(rewritten).toContain("asset://localhost/");
    expect(rewritten).not.toContain('src=".inknote/assets/');
  });
});
