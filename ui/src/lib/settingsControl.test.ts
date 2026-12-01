import { beforeEach, describe, expect, it, vi } from "vitest";

const activeLlm = {
  provider: "deepseek",
  model: "deepseek-chat",
  base_url: "https://api.deepseek.com",
  reasoning_effort: "medium" as const,
  max_output_tokens: 4096,
  temperature: 0.7,
  context_window_tokens: 64000,
};

const saveLlmProfile = vi.fn(async () => undefined);
const setActiveLlm = vi.fn(async () => undefined);
const getActiveLlm = vi.fn(async () => ({ ...activeLlm }));
const restartSidecar = vi.fn(async () => undefined);
const pingSidecar = vi.fn(async () => true);

vi.mock("./tauri", () => ({
  api: {
    getActiveLlm: () => getActiveLlm(),
    saveLlmProfile: (...args: unknown[]) => saveLlmProfile(...(args as [])),
    setActiveLlm: (...args: unknown[]) => setActiveLlm(...(args as [])),
    restartSidecar: () => restartSidecar(),
    pingSidecar: () => pingSidecar(),
  },
}));

import { useI18n } from "../i18n";
import { useThemeStore } from "../stores/themeStore";
import {
  activateLlmProfile,
  clearSettingsDrafts,
  commitSettings,
  discardSettings,
  getSettingsDraft,
  stageSettings,
} from "./settingsControl";

describe("设置控制：草稿、冲突与保存语义", () => {
  beforeEach(() => {
    clearSettingsDrafts();
    saveLlmProfile.mockClear();
    setActiveLlm.mockClear();
    getActiveLlm.mockClear();
    useThemeStore.getState().setTheme("light");
    useI18n.getState().setLocale("zh-CN");
  });

  it("未登记的设置组直接报 unsupported，并说明首批范围", async () => {
    const result = await stageSettings("search", { pageSize: 10 });
    expect(result.ok).toBe(false);
    expect(result.code).toBe("unsupported");
    expect(result.summary).toContain("appearance");
  });

  it("未登记字段被拒，并列出该组允许的字段", async () => {
    const result = await stageSettings("appearance", { fontSize: 14 });
    expect(result.ok).toBe(false);
    expect(result.code).toBe("invalid_args");
    expect(result.validation?.fontSize).toContain("theme");
  });

  it("暂存只写草稿，不动任何配置", async () => {
    const result = await stageSettings("appearance", { theme: "dark" });
    expect(result.ok).toBe(true);
    expect(result.revision).toBe(1);
    expect(result.baseConfigRevision).toBeTruthy();
    expect(useThemeStore.getState().theme).toBe("light");
    expect(getSettingsDraft("appearance")?.changes).toEqual({ theme: "dark" });
  });

  it("提交即时项后真的生效，并清空草稿", async () => {
    const staged = await stageSettings("appearance", { theme: "dark", locale: "en-US" });
    const commit = await commitSettings("appearance", staged.draftId!, staged.revision);
    expect(commit.ok).toBe(true);
    expect(commit.code).toBe("ok");
    expect(commit.saved).toBe(true);
    expect(commit.applied).toEqual(["theme", "locale"]);
    expect(useThemeStore.getState().theme).toBe("dark");
    expect(useI18n.getState().locale).toBe("en-US");
    expect(getSettingsDraft("appearance")).toBeNull();
  });

  it("人工改了同组配置后，旧草稿提交以冲突停止且不覆盖人工值", async () => {
    const staged = await stageSettings("appearance", { theme: "dark" });
    useThemeStore.getState().setTheme("glass");
    const commit = await commitSettings("appearance", staged.draftId!, staged.revision);
    expect(commit.ok).toBe(false);
    expect(commit.code).toBe("revision_conflict");
    expect(commit.saved).toBe(false);
    expect(useThemeStore.getState().theme).toBe("glass");
  });

  it("向同一草稿追加字段不重设基线，人工改动仍能被检出", async () => {
    const first = await stageSettings("appearance", { theme: "dark" });
    const second = await stageSettings("appearance", { locale: "en-US" }, first.draftId);
    expect(second.ok).toBe(true);
    expect(second.baseConfigRevision).toBe(first.baseConfigRevision);
    expect(second.revision).toBe(2);
    useThemeStore.getState().setTheme("glass");
    const commit = await commitSettings("appearance", second.draftId!, second.revision);
    expect(commit.code).toBe("revision_conflict");
    expect(useThemeStore.getState().theme).toBe("glass");
  });

  it("profile 保存只落盘不激活，未改字段沿用现值", async () => {
    const staged = await stageSettings("llm_profile", {
      model: "deepseek-reasoner",
      reasoningEffort: "high",
    });
    expect(staged.ok).toBe(true);
    const commit = await commitSettings("llm_profile", staged.draftId!, staged.revision);
    expect(commit.ok).toBe(true);
    expect(saveLlmProfile).toHaveBeenCalledTimes(1);
    const [provider, model, baseUrl, options] = saveLlmProfile.mock.calls[0] as unknown as [
      string,
      string,
      string,
      Record<string, unknown>,
    ];
    expect(provider).toBe("deepseek");
    expect(model).toBe("deepseek-reasoner");
    expect(baseUrl).toBe("https://api.deepseek.com");
    expect(options.reasoningEffort).toBe("high");
    expect(options.maxOutputTokens).toBe(4096);
    expect(options.temperature).toBe(0.7);
    // 没有激活意图就不该碰激活通道：保存 profile ≠ 切换当前模型。
    expect(setActiveLlm).not.toHaveBeenCalled();
    expect(commit.summary).toContain("尚未激活");
  });

  it("同组第二个草稿被拒，避免出现两个真源", async () => {
    const first = await stageSettings("appearance", { theme: "dark" });
    const second = await stageSettings("appearance", { theme: "glass" }, "draft-other");
    expect(second.ok).toBe(false);
    expect(second.summary).toContain(first.draftId!);
    expect(getSettingsDraft("appearance")?.changes).toEqual({ theme: "dark" });
  });

  it("激活类字段在本切片拒绝，不假装已完成切换", async () => {
    const result = await stageSettings("llm_profile", { activate: true });
    expect(result.ok).toBe(false);
    expect(result.validation?.activate).toContain("激活");
  });

  it("丢弃草稿不改配置", async () => {
    const staged = await stageSettings("appearance", { theme: "dark" });
    const discarded = discardSettings("appearance", staged.draftId);
    expect(discarded.ok).toBe(true);
    expect(useThemeStore.getState().theme).toBe("light");
    expect(getSettingsDraft("appearance")).toBeNull();
  });

  it("草稿版本不一致时拒绝提交", async () => {
    const staged = await stageSettings("appearance", { theme: "dark" });
    const commit = await commitSettings("appearance", staged.draftId!, staged.revision! + 1);
    expect(commit.code).toBe("revision_conflict");
    expect(useThemeStore.getState().theme).toBe("light");
  });
});


describe("全局激活与安全重启（S6）", () => {
  beforeEach(() => {
    clearSettingsDrafts();
    saveLlmProfile.mockClear();
    setActiveLlm.mockClear();
    restartSidecar.mockClear();
    pingSidecar.mockClear();
    pingSidecar.mockResolvedValue(true);
  });

  it("带运行身份一律 busy：不重启承载自己的 sidecar", async () => {
    const out = await activateLlmProfile({ runId: "run-1" });
    expect(out.ok).toBe(false);
    expect(out.code).toBe("busy");
    expect(out.summary).toContain("设置页");
    expect(restartSidecar).not.toHaveBeenCalled();
    expect(setActiveLlm).not.toHaveBeenCalled();
  });

  it("还有别的对话在跑时 busy，且不先写配置再拒绝", async () => {
    const out = await activateLlmProfile({ activeRuns: ["run-a", "run-b"] });
    expect(out.code).toBe("busy");
    expect(out.summary).toContain("2");
    expect(restartSidecar).not.toHaveBeenCalled();
    expect(saveLlmProfile).not.toHaveBeenCalled();
  });

  it("空闲时保存、激活、重启并确认就绪", async () => {
    await stageSettings("llm_profile", { model: "deepseek-reasoner" });
    const out = await activateLlmProfile({ activeRuns: [] });
    expect(out.ok).toBe(true);
    expect(out.saved).toBe(true);
    expect(out.activated).toBe(true);
    expect(out.runtimeReady).toBe(true);
    expect(out.restartRequired).toBe(false);
    expect(saveLlmProfile).toHaveBeenCalledTimes(1);
    expect(setActiveLlm).toHaveBeenCalledTimes(1);
    expect(restartSidecar).toHaveBeenCalledTimes(1);
    expect(pingSidecar).toHaveBeenCalledTimes(1);
    expect(getSettingsDraft("llm_profile")).toBeNull();
  });

  it("重启失败是部分成功：已保存与已激活如实保留，不回滚", async () => {
    await stageSettings("llm_profile", { model: "deepseek-reasoner" });
    restartSidecar.mockRejectedValueOnce(new Error("boom"));
    const out = await activateLlmProfile({ activeRuns: [] });
    expect(out.ok).toBe(false);
    expect(out.saved).toBe(true);
    expect(out.activated).toBe(true);
    expect(out.failedStep).toBe("restart");
    expect(out.summary).toContain("重启");
  });

  it("健康检查未通过时不宣称就绪，也不重放", async () => {
    pingSidecar.mockResolvedValueOnce(false);
    const out = await activateLlmProfile({ activeRuns: [] });
    expect(out.ok).toBe(false);
    expect(out.failedStep).toBe("health");
    expect(restartSidecar).toHaveBeenCalledTimes(1);
    expect(out.summary).toContain("不要重放");
  });
});
