export type ReleaseChannel = "stable" | "preview";

export function formatAppVersion(version: string | null | undefined, fallback: string): string {
  const normalized = version?.trim().replace(/^v/i, "");
  return normalized ? `v${normalized}` : fallback;
}

export function releaseChannel(version: string): ReleaseChannel {
  return version.includes("-") ? "preview" : "stable";
}
