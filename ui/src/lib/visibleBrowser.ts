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

/** 会话级可见浏览器的控制动作，UI 侧统一从这里取类型。 */
export type VisibleBrowserAction = "start" | "takeover" | "return" | "close";

export async function visibleBrowserControl(
  conversationId: string,
  action: VisibleBrowserAction,
): Promise<VisibleBrowserStatus> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<VisibleBrowserStatus>(
    port,
    `/visible-browser/${encodeURIComponent(conversationId)}/${action}`,
    { method: "POST", body: {} },
  );
}
