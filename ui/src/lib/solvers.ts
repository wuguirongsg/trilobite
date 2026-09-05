import {
  requestSidecarJson,
  resolveSidecarPort,
} from "./sidecar";

export interface SolversInstallResponse {
  success: boolean;
  message: string;
  packages: string[];
}

export interface SolversStatusResponse {
  packages: Record<string, boolean>;
  diagnostics?: Record<string, string>;
}

export async function getSolverStatus(): Promise<SolversStatusResponse> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<SolversStatusResponse>(port, "/solvers/status", {
    method: "GET",
  });
}

export async function installSolverPackages(): Promise<SolversInstallResponse> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<SolversInstallResponse>(port, "/solvers/install", {
    method: "POST",
  });
}
