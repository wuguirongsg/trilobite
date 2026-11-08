import { describe, expect, it } from "vitest";
import { assetDirectoryUrl, buildDraftDocument } from "./htmlPreview";

describe("assetDirectoryUrl", () => {
  it("turns an asset file URL into its directory URL", () => {
    expect(assetDirectoryUrl("asset://localhost/Users/me/pages/index.html"))
      .toBe("asset://localhost/Users/me/pages/");
    // Windows 侧 convertFileSrc 走 http 形式，驱动器路径是编码过的。
    expect(assetDirectoryUrl("http://asset.localhost/C%3A/work/a/b.htm"))
      .toBe("http://asset.localhost/C%3A/work/a/");
  });

  it("returns null for values the URL parser rejects", () => {
    expect(assetDirectoryUrl("not a url")).toBeNull();
  });
});

describe("buildDraftDocument", () => {
  it("injects base right after the existing head tag", () => {
    const html = "<!doctype html><html><head><meta charset=\"utf-8\"></head><body>x</body></html>";
    expect(buildDraftDocument(html, "asset://localhost/Users/me/p/")).toBe(
      '<!doctype html><html><head><base href="asset://localhost/Users/me/p/"><meta charset="utf-8"></head><body>x</body></html>',
    );
  });

  it("prepends base when the draft has no head element", () => {
    expect(buildDraftDocument("<div>hi</div>", "asset://localhost/d/"))
      .toBe('<base href="asset://localhost/d/"><div>hi</div>');
  });

  it("leaves the draft untouched when the directory is unknown", () => {
    expect(buildDraftDocument("<p>x</p>", null)).toBe("<p>x</p>");
  });

  it("escapes the base href so it cannot break out of the attribute", () => {
    expect(buildDraftDocument("<head></head>", 'asset://h/"><script>'))
      .toBe('<head><base href="asset://h/&quot;&gt;&lt;script&gt;"></head>');
  });
});
