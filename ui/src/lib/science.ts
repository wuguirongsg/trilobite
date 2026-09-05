import {
  requestSidecarJson,
  resolveSidecarPort,
} from "./sidecar";

export interface ScienceInstallResponse {
  success: boolean;
  message: string;
  packages: string[];
}

export async function installSciencePackages(): Promise<ScienceInstallResponse> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<ScienceInstallResponse>(port, "/science/install", {
    method: "POST",
  });
}
