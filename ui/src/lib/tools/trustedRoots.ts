// 可信工作根（Trusted Roots）配置的前端访问层。
import { resolveSidecarPort, requestSidecarJson, SidecarNotReadyError } from "../sidecar";

export interface TrustedRoot {
  path: string;
  scope: "ro" | "rw";
  source: "user" | "suggested";
  active: boolean;
}

export interface TrustedRootCandidate {
  path: string;
  scope: "ro" | "rw";
  reason: string;
}

export async function fetchTrustedRoots(): Promise<TrustedRoot[]> {
  const port = await resolveSidecarPort();
  const data = await requestSidecarJson<{ roots: TrustedRoot[] }>(port, "/trusted-roots");
  return data.roots;
}

export async function addTrustedRoot(
  path: string,
  scope: TrustedRoot["scope"],
): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, "/trusted-roots", {
    method: "POST",
    body: { path, scope, source: "user" },
  });
}

export async function removeTrustedRoot(path: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/trusted-roots?path=${encodeURIComponent(path)}`, {
    method: "DELETE",
  });
}

export async function fetchTrustedRootCandidates(): Promise<TrustedRootCandidate[]> {
  const port = await resolveSidecarPort();
  const data = await requestSidecarJson<{ candidates: TrustedRootCandidate[] }>(
    port,
    "/trusted-roots/suggest",
  );
  return data.candidates;
}

export function trustedRootsErrorReason(err: unknown): "not_started" | "no_port" | "unknown" {
  if (err instanceof SidecarNotReadyError) {
    return err.reason === "not_started" ? "not_started" : "no_port";
  }
  return "unknown";
}
