import { beforeAll, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { VideoEmbed } from "./VideoEmbed";
import { useI18n } from "../../i18n";

beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

describe("VideoEmbed", () => {
  it("renders a native player with controls and caption (REQ-340/341)", () => {
    const html = renderToStaticMarkup(
      <VideoEmbed src="asset://localhost/demo.mp4" caption="程序化视频" width={1024} height={768} />,
    );
    expect(html).toContain("<video");
    expect(html).toContain('src="asset://localhost/demo.mp4"');
    expect(html).toContain("controls");
    expect(html).toContain("程序化视频");
  });

  it("renders the fallback when no playable src is resolved yet", () => {
    const html = renderToStaticMarkup(
      <VideoEmbed src={null} fallback={<span>视频正在渲染</span>} />,
    );
    expect(html).toContain("视频正在渲染");
    expect(html).not.toContain("<video");
  });
});
