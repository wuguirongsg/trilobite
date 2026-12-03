// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
const mocks = vi.hoisted(() => ({
  context: vi.fn(), status: vi.fn(), setConfig: vi.fn(), apply: vi.fn(), control: vi.fn(), deleteKey: vi.fn(), setKey: vi.fn(), stop: vi.fn(), testOutput: vi.fn(), speakers: vi.fn(),
}));
vi.mock("../../lib/tauri", () => ({ api: { setApiKey: mocks.setKey, deleteApiKey: mocks.deleteKey } }));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn(async () => () => undefined) }));
vi.mock("../../lib/voice/client", async () => {
  // voiceConfigPending 用真实实现：它是 pending 判定的核心口径，替身漂移就测不出回归。
  const actual = await vi.importActual<typeof import("../../lib/voice/client")>("../../lib/voice/client");
  return {
    getVoiceContext: mocks.context, voiceStatus: mocks.status, setVoiceConfig: mocks.setConfig, applyVoiceConfig: mocks.apply,
    voiceConnection: vi.fn(async () => ({})), voiceFetch: mocks.control,
    // refresh 会依次调用 voiceModels / voiceSpeakers，缺一个就 TypeError 把整页标成「暂不可用」。
    voiceModels: vi.fn(async () => null), voiceSpeakers: mocks.speakers,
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
/** React 受控 input 只能走原生 setter + input 事件，直接赋 value 会被 state 覆盖回去。 */
function setInputValue(input: HTMLInputElement, value: string) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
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
  // 音色目录：一个已实测（同时覆盖中文与外语）、一个未实测中文，用于验证分组与筛选。
  mocks.speakers.mockResolvedValue({ default: "zh_female_vv_uranus_bigtts", speakers: [
    { voice_type: "zh_female_vv_uranus_bigtts", name: "Vivi 2.0", language: "中文", languages: ["zh"], group: "verified", verified: true },
    { voice_type: "ja_female_bv522_uranus_bigtts", name: "Hana", language: "日语", languages: ["ja"], group: "verified", verified: true },
    { voice_type: "zh_female_xiaohe_uranus_bigtts", name: "小何 2.0", language: "中文", languages: ["zh"], group: "zh", verified: false },
  ] });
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
    // 默认音色 Vivi 只读中文，中文界面下台词用中文；换成英语音色时这里会变成英文台词。
    expect(mocks.testOutput).toHaveBeenCalledWith("惊喜",
      "原来是这样，我再核对一下。详细结果会放在文字里，这里只把结论说清楚。");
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
  it("filters the speaker list and fills the field when an option is picked", async () => {
    await mount();
    const input = container.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    // 打开候选时分组标题要出现，否则用户看不出「已实测」和「未验证」的区别。
    await act(async () => { input.dispatchEvent(new FocusEvent("focusin", { bubbles: true })); });
    expect(container.textContent).toContain("已实测可用");
    expect(container.textContent).toContain("中文");
    // 输入即过滤：只剩日语那条，未实测的中文音色被筛掉。
    await act(async () => { setInputValue(input, "ja"); });
    expect(container.textContent).toContain("Hana");
    expect(container.textContent).not.toContain("小何 2.0");
    await act(async () => {
      [...container.querySelectorAll<HTMLButtonElement>('[role="option"]')]
        .find((node) => node.textContent?.includes("Hana"))!.click();
    });
    expect(input.value).toBe("ja_female_bv522_uranus_bigtts");
    // 选中后收起面板，别一直挡着下面的字段。
    expect(container.querySelector('[role="listbox"]')).toBeNull();
  });
  it("shows the speaker language tag in the interface language", async () => {
    useI18n.setState({ locale: "en-US" });
    await mount();
    const input = container.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    await act(async () => { input.dispatchEvent(new FocusEvent("focusin", { bubbles: true })); });
    // 音色名（Hana / Vivi 2.0）保持官方原名不翻译，只有语种标签跟界面语言走。
    expect(container.textContent).toContain("Japanese");
    expect(container.textContent).not.toContain("日语");
    expect(container.textContent).toContain("Hana");
  });
  it("keeps a hand-typed voice id that is not in the catalog", async () => {
    await mount();
    const input = container.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    await act(async () => { setInputValue(input, "ICL_uranus_zh_female_kefuwanjun_tob"); });
    expect(input.value).toBe("ICL_uranus_zh_female_kefuwanjun_tob");
    // 清单外的手填值要提示「自定义」，但不能阻止保存——后端本来就不做白名单。
    expect(container.textContent).toContain("使用自定义音色 ID");
    expect(button("仅保存配置").disabled).toBe(false);
  });
  it("keeps the field usable when the speaker catalog cannot be loaded", async () => {
    mocks.speakers.mockRejectedValueOnce(new Error("voice service not ready"));
    await mount();
    const input = container.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    expect(input.value).toBe("zh_female_vv_uranus_bigtts");
    expect(input.disabled).toBe(false);
    expect(button("仅保存配置").disabled).toBe(false);
  });
});
