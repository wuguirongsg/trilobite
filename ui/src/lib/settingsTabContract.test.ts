import { describe, expect, it } from "vitest";
import settingsPageSource from "../components/SettingsPage.tsx?raw";
import hostSource from "../../../src-tauri/src/app_control.rs?raw";
import voiceSource from "../../../sidecar/tlb_agent/voice/read_tools.py?raw";

/**
 * 设置栏目契约。
 *
 * 栏目名单存在三份手写副本：UI 的 TABS、Host 的 settings.open_tab 白名单、
 * 语音侧的 OpenSettings 参数模型。任意一处漏更新就会出现两种真实故障：
 * 名单少了 → 界面上存在的栏目切不过去（events 就发生过）；
 * 名单多了 → 切到一个不存在的栏目，内容区空白（vault / trash 曾如此）。
 *
 * 这里直接读三处源文件比对，而不是各测各的：只有互相校验才能发现漂移。
 * 用 ?raw 导入源码文本，避免引入 node 类型依赖。提取规则依赖源码形态，
 * 规则过期时会明确报错而不是静默通过。
 */
function quotedIds(text: string): string[] {
  return [...text.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]).sort();
}

function extract(pattern: RegExp, text: string, label: string): string {
  const matched = pattern.exec(text);
  if (!matched) {
    throw new Error(`未能从 ${label} 提取栏目列表，提取规则可能已与源码形态脱节`);
  }
  return matched[1];
}

describe("设置栏目在 UI / Host / 语音侧保持一致", () => {
  const uiTabs = [
    ...extract(
      /const TABS[^=]*=\s*\[([\s\S]*?)\n\];/,
      settingsPageSource,
      "SettingsPage.tsx 的 TABS",
    ).matchAll(/id:\s*"([a-z_]+)"/g),
  ]
    .map((match) => match[1])
    .sort();

  it("UI 至少能提取到栏目，避免规则失效后空集合互相等", () => {
    expect(uiTabs.length).toBeGreaterThan(5);
  });

  it("Host 的 settings.open_tab 白名单与 UI 一致", () => {
    const host = quotedIds(
      extract(
        /fn validate_settings_tab[\s\S]*?let allowed = \[([\s\S]*?)\];/,
        hostSource,
        "app_control.rs 的 validate_settings_tab",
      ),
    );
    expect(host).toEqual(uiTabs);
  });

  it("语音侧 OpenSettings 与 UI 一致", () => {
    const voice = quotedIds(
      extract(
        /class OpenSettings\(Arguments\):[\s\S]*?tab: Literal\[([\s\S]*?)\]/,
        voiceSource,
        "read_tools.py 的 OpenSettings",
      ),
    );
    expect(voice).toEqual(uiTabs);
  });
});
