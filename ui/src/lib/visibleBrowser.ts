import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

export interface VisibleBrowserStatus {
  open: boolean;
  owner: "agent" | "human" | null;
  active?: number;
  tabs: { id: number; url: string }[];
  epoch?: number;
}

export async function visibleBrowserStatus(conversationId: string): Promise<VisibleBrowserStatus> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<VisibleBrowserStatus>(
    port,
    `/visible-browser/${encodeURIComponent(conversationId)}`,
  );
}

export async function visibleBrowserControl(
  conversationId: string,
  action: "start" | "takeover" | "return" | "close",
): Promise<VisibleBrowserStatus> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<VisibleBrowserStatus>(
    port,
    `/visible-browser/${encodeURIComponent(conversationId)}/${action}`,
    { method: "POST", body: {} },
  );
}
