import { describe, expect, it } from "vitest";
import { formatAppVersion, releaseChannel } from "./appVersion";

describe("app version presentation", () => {
  it("normalizes a runtime version to one v prefix", () => {
    expect(formatAppVersion("0.3.0", "—")).toBe("v0.3.0");
    expect(formatAppVersion("v0.3.0-beta.2", "—")).toBe("v0.3.0-beta.2");
  });

  it("uses a localized fallback when runtime metadata is unavailable", () => {
    expect(formatAppVersion(null, "未知")).toBe("未知");
    expect(formatAppVersion("  ", "Unknown")).toBe("Unknown");
  });

  it("classifies prerelease versions as preview builds", () => {
    expect(releaseChannel("0.3.0")).toBe("stable");
    expect(releaseChannel("0.3.0-beta.2")).toBe("preview");
  });
});
