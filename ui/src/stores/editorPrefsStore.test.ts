import { describe, expect, it } from "vitest";
import { resolveMonacoTheme } from "./editorPrefsStore";

describe("resolveMonacoTheme", () => {
  it("follows the app contrast when theme is auto", () => {
    expect(resolveMonacoTheme("auto", "light")).toBe("vs");
    expect(resolveMonacoTheme("auto", "dark")).toBe("vs-dark");
  });

  it("uses an explicit monaco theme as-is", () => {
    expect(resolveMonacoTheme("hc-black", "light")).toBe("hc-black");
  });
});
