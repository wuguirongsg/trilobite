// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
const mocks = vi.hoisted(() => ({
  context: vi.fn(), status: vi.fn(), setConfig: vi.fn(), apply: vi.fn(), control: vi.fn(), deleteKey: vi.fn(), setKey: vi.fn(), stop: vi.fn(), testOutput: vi.fn(),
}));
vi.mock("../../lib/tauri", () => ({ api: { setApiKey: mocks.setKey, deleteApiKey: mocks.deleteKey } }));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn(async () => () => undefined) }));
vi.mock("../../lib/voice/client", async () => {
  // voiceConfigPending 用真实实现：它是 pending 判定的核心口径，替身漂移就测不出回归。
  const actual = await vi.importActual<typeof import("../../lib/voice/client")>("../../lib/voice/client");
  return {
    getVoiceContext: mocks.context, voiceStatus: mocks.status, setVoiceConfig: mocks.setConfig, applyVoiceConfig: mocks.apply,
    voiceConnection: vi.fn(async () => ({})), voiceFetch: mocks.control,
    voiceConfigPending: actual.voiceConfigPending,
  };
});
vi.mock("../../lib/voice/controller", () => ({ stopVoice: mocks.stop, resumeVoice: vi.fn(), testVoiceOutput: mocks.testOutput,
  useVoiceStore: () => ({ phase: "idle", error: "", speechText: "" }),
}));
vi.mock("../agent/VoiceControls", () => ({ VoiceControls: ({ disabled }: { disabled: boolean }) => <button disabled={disabled}>录音测试</button> }));
import { SettingsVoiceTab } from "./SettingsVoiceTab";
import { useI18n } from "../../i18n";
const config = { enabled: true, narration_enabled: true, credential_revision: 1, asr_provider: "doubao", tts_provider: "doubao",
  doubao: { asr_resource_id: "volc.seedasr.sauc.duration", tts_resource_id: "seed-tts-2.0", speaker: "zh_female_vv_uranus_bigtts" } };
let root: Root, container: HTMLDivElement;
async function mount() { await act(async () => { root.render(<SettingsVoiceTab />); }); }
function button(label: string) { return [...container.querySelectorAll("button")].find((node) => node.textContent === label)!; }
function tab(label: string) {
  return [...container.querySelectorAll<HTMLElement>('[role="tab"]')].find((node) => (node.textContent ?? "").startsWith(label))!;
}
/** 测试控件都收在弹层里，断言前必须先打开。 */
async function openTest() { await act(async () => { button("语音测试").click(); }); }
beforeEach(() => {
  vi.clearAllMocks();
  // 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
  useI18n.setState({ locale: "zh-CN" });
  (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
  mocks.context.mockResolvedValue({ allowed: true, key_saved: true, config });
  mocks.status.mockResolvedValue({ config, enabled: true, narration_enabled: true, key_loaded: true, asr: "unverified", tts: "verified" });
  mocks.testOutput.mockResolvedValue(undefined);
  mocks.control.mockImplementation(async (_conn, path) => path === "/status" ? { json: async () => ({ enabled: true, narration_enabled: true }) } : {});
});
afterEach(() => { act(() => root.unmount()); container.remove(); });
describe("voice settings", () => {
  it("identifies a rejected desktop origin without blaming the sidecar", async () => {
    mocks.context.mockRejectedValueOnce("untrusted voice UI");
    await mount();
    expect(container.textContent).toContain("当前窗口未通过语音访问校验，请重新启动更新后的桌面程序");
    expect(container.textContent).not.toContain("请确认桌面服务已启动");
    expect(mocks.status).not.toHaveBeenCalled();
  });
  it("keeps saved settings visible when only the sidecar is unavailable", async () => {
    mocks.status.mockRejectedValueOnce(new Error("connection refused"));
    await mount();
    expect(container.textContent).toContain("豆包语音凭据");
    expect(container.textContent).toContain("有待应用配置");
    await openTest();
    expect(button("录音测试").disabled).toBe(true);
  });
  it("shows independent ASR/TTS test states and never returns saved plaintext", async () => {
    await mount();
    await openTest();
    expect(container.textContent).toContain("输入：尚未测试");
    expect(container.textContent).toContain("输出：服务调用成功");
    expect(container.querySelector<HTMLInputElement>('input[type="password"]')!.value).toBe("");
    expect(button("录音测试").disabled).toBe(false);
  });
  it("blocks testing when a saved credential revision has not been applied", async () => {
    mocks.status.mockResolvedValue({ config: { ...config, credential_revision: 0 }, enabled: true, key_loaded: true });
    await mount();
    expect(container.textContent).toContain("有待应用配置");
    await openTest();
    expect(button("录音测试").disabled).toBe(true);
    expect(button("试听音色").disabled).toBe(true);
    expect(container.querySelector<HTMLSelectElement>('[aria-label="试听语气"]')!.disabled).toBe(true);
  });
  it("uses a temporary tone for audition without saving it into voice configuration", async () => {
    await mount();
    await openTest();
    const select = container.querySelector<HTMLSelectElement>('[aria-label="试听语气"]')!;
    expect(select.value).toBe("自然");
    expect([...select.options].map((option) => option.value)).toEqual(["自然", "疑问", "惊喜", "轻松", "认真"]);
    await act(async () => { select.value = "惊喜"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    await act(async () => { button("试听音色").click(); });
    expect(mocks.testOutput).toHaveBeenCalledWith("惊喜");
    expect(mocks.setConfig).not.toHaveBeenCalled();
    expect(mocks.apply).not.toHaveBeenCalled();
    expect(container.textContent).toContain("任务旁白由模型选择");
  });
  it("immediately closes speech before deleting a stored key", async () => {
    await mount(); await act(async () => { button("删除 Key").click(); });
    expect(mocks.control).toHaveBeenCalledWith({}, "/control", { enabled: false, narration_enabled: false });
    expect(mocks.deleteKey).toHaveBeenCalledWith("voice_doubao");
    expect(mocks.control.mock.invocationCallOrder[0]).toBeLessThan(mocks.deleteKey.mock.invocationCallOrder[0]);
    expect(mocks.stop).toHaveBeenCalled();
  });
  it("does not treat backend-only config fields as an unapplied change", async () => {
    // 回归：后端 model_dump() 会带前端没有的 doubao.fallback_speaker。
    // 用全量 JSON.stringify 比较时两边永远不等，pending 恒为真，测试按钮永久禁用。
    mocks.status.mockResolvedValue({
      config: { ...config, doubao: { ...config.doubao, fallback_speaker: "zh_female_yingyujiaoxue_uranus_bigtts" } },
      enabled: true, narration_enabled: true, key_loaded: true, asr: "unverified", tts: "unverified",
    });
    await mount();
    expect(container.textContent).not.toContain("有待应用配置");
    await openTest();
    expect(button("录音测试").disabled).toBe(false);
    expect(button("试听音色").disabled).toBe(false);
  });
  it("keeps testing available when only the narration switch differs", async () => {
    // 旁白开关与测试无关，不该锁住测试按钮。
    mocks.status.mockResolvedValue({ config, enabled: true, narration_enabled: false, key_loaded: true, asr: "unverified", tts: "unverified" });
    await mount();
    expect(container.textContent).toContain("有待应用配置");
    await openTest();
    expect(button("录音测试").disabled).toBe(false);
  });
  it("persists the new config before requesting a service restart", async () => {
    await mount(); await act(async () => { button("保存并重启服务").click(); });
    expect(mocks.setConfig).toHaveBeenCalledWith(config);
    expect(mocks.setConfig.mock.invocationCallOrder[0]).toBeLessThan(mocks.apply.mock.invocationCallOrder[0]);
  });
  it("only shows the backend details of the selected tab", async () => {
    await mount();
    // 默认豆包：本地引擎细节不该占屏。
    expect(container.textContent).toContain("豆包语音凭据");
    expect(container.textContent).not.toContain("模型目录");
    await act(async () => { tab("本地语音引擎").click(); });
    expect(container.textContent).toContain("模型目录");
    expect(container.textContent).not.toContain("豆包语音凭据");
    expect(tab("本地语音引擎").getAttribute("aria-selected")).toBe("true");
  });
  it("defaults to the local tab when both directions already use local models", async () => {
    const local = { ...config, asr_provider: "local" as const, tts_provider: "local" as const };
    mocks.context.mockResolvedValue({ allowed: true, key_saved: true, config: local });
    mocks.status.mockResolvedValue({ config: local, enabled: true, narration_enabled: true, key_loaded: true, asr: "unverified", tts: "unverified" });
    await mount();
    expect(tab("本地语音引擎").getAttribute("aria-selected")).toBe("true");
    expect(container.textContent).toContain("模型目录");
  });
  it("allows saving and restarting on a local-only setup without a doubao key", async () => {
    const local = { ...config, asr_provider: "local" as const, tts_provider: "local" as const };
    mocks.context.mockResolvedValue({ allowed: true, key_saved: false, config: local });
    mocks.status.mockResolvedValue({ config: local, enabled: true, narration_enabled: true, key_loaded: false, asr: "unverified", tts: "unverified" });
    await mount();
    // 只用本地引擎时不该被豆包 Key 卡住。
    expect(button("保存并重启服务").disabled).toBe(false);
  });
  it("opens the testing dialog from the entry button and stops speech when closed", async () => {
    await mount();
    expect(container.querySelector('[role="dialog"]')).toBeNull();
    await openTest();
    expect(container.querySelector('[role="dialog"]')).not.toBeNull();
    expect(container.textContent).toContain("试听语气");
    await act(async () => { container.querySelector<HTMLButtonElement>('[aria-label="关闭语音测试"]')!.click(); });
    expect(container.querySelector('[role="dialog"]')).toBeNull();
    expect(mocks.stop).toHaveBeenCalledWith("voice-settings-test");
  });
  it("keeps the lifted tab outside any overflow-hidden ancestor so it is not clipped", async () => {
    // 回归：tabs-lift 的选中项要凸出面板上边缘，祖先一旦有 overflow-hidden 就会被裁掉，
    // Tab 又会退化成两个孤立的盒子。
    await mount();
    const list = container.querySelector('[role="tablist"]')!;
    expect((list.nextElementSibling as HTMLElement).className).toContain("rounded-xl");
    let node: HTMLElement | null = list.parentElement;
    while (node && node !== container) {
      expect(node.className).not.toContain("overflow-hidden");
      node = node.parentElement;
    }
  });
});
