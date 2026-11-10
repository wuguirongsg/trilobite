// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const sidecarMock = vi.hoisted(() => ({ postAuthDecision: vi.fn().mockResolvedValue(undefined) }));
vi.mock("../../lib/sidecar", () => sidecarMock);
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));

import { AuthAttentionQueue, type AuthAttentionItem } from "./AuthAttentionQueue";
import { parseEnvLines } from "../../lib/mcp/api";

function item(mcp: AuthAttentionItem["auth"]["mcp"]): AuthAttentionItem {
  return {
    runId: "run-1234567890",
    conversationId: "c1",
    conversationLabel: "会话",
    port: 1234,
    auth: { requestId: "req-1", name: "mcp_fx__echo", detail: "MCP · fx · echo", mcp },
  };
}

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  sidecarMock.postAuthDecision.mockClear();
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

function buttons(): HTMLButtonElement[] {
  return Array.from(host.querySelectorAll("button"));
}

function labelOf(b: HTMLButtonElement) {
  return b.textContent ?? "";
}

describe("AuthAttentionQueue · MCP 审批", () => {
  it("只读档显示 仅这次 / 本会话 / 始终 与拒绝", () => {
    act(() => {
      root.render(
        <AuthAttentionQueue
          items={[item({ tier: "read", serverName: "fx", tool: "echo", allowSession: true, allowAlways: true })]}
          onResolved={() => {}}
        />,
      );
    });
    const labels = buttons().map(labelOf);
    expect(labels).toEqual(["agent.deny", "mcp.approval.once", "mcp.approval.session", "mcp.approval.always"]);
  });

  it("外部副作用档不出现 始终允许 / 本会话允许", () => {
    act(() => {
      root.render(
        <AuthAttentionQueue
          items={[item({ tier: "external", serverName: "fx", tool: "echo", allowSession: false, allowAlways: false })]}
          onResolved={() => {}}
        />,
      );
    });
    expect(buttons().map(labelOf)).toEqual(["agent.deny", "mcp.approval.once"]);
  });

  it("点击 始终允许 提交 choice=always", async () => {
    act(() => {
      root.render(
        <AuthAttentionQueue
          items={[item({ tier: "read", serverName: "fx", tool: "echo", allowSession: true, allowAlways: true })]}
          onResolved={() => {}}
        />,
      );
    });
    const always = buttons().find((b) => labelOf(b) === "mcp.approval.always")!;
    await act(async () => {
      always.click();
    });
    expect(sidecarMock.postAuthDecision).toHaveBeenCalledWith(1234, "req-1", true, "always");
  });

  it("普通工具审批保持原有两个按钮，不带 choice", async () => {
    act(() => {
      root.render(<AuthAttentionQueue items={[item(undefined)]} onResolved={() => {}} />);
    });
    expect(buttons().map(labelOf)).toEqual(["agent.deny", "agent.approve"]);
    await act(async () => {
      buttons()[1].click();
    });
    expect(sidecarMock.postAuthDecision).toHaveBeenCalledWith(1234, "req-1", true, undefined);
  });
});

describe("parseEnvLines", () => {
  it("解析 NAME=value，忽略空行与无等号行，值中允许等号", () => {
    expect(parseEnvLines("A=1\n\nbad line\nB=x=y\n=novalue")).toEqual({ A: "1", B: "x=y" });
  });
});
