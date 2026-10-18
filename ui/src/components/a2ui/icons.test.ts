/** A2UI 图标适配注册表（R2 / REQ-68）的守卫测试。
 *
 * 重点防「静默降级」：导出名写错时组件渲染成空，界面不报错但图标消失。
 * 这里把「键集合 = 契约白名单」钉住，并把每个键真渲染一次，确认拿到的是 svg 而不是空组件。
 */

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { A2UI_ICONS, resolveA2uiIcon } from "./icons";

/** 与 sidecar `tlb_agent/a2ui/catalog.py` 的 `ICON_NAMES` 一致；
 *  Python 侧由 `tests/test_a2ui_contract.py::test_icon_whitelist_matches_installed_lucide` 再巩固一遍。 */
const EXPECTED_ICON_NAMES = [
  "arrow-left", "arrow-right", "book", "building", "calendar", "check", "chevron-down",
  "chevron-right", "clock", "cloud", "code", "copy", "download", "droplet", "edit",
  "external-link", "eye", "file", "folder", "heart", "info", "link", "list", "lock",
  "mail", "map-pin", "minus", "moon", "pause", "phone", "plane", "play", "plus",
  "refresh-cw", "search", "send", "settings", "share", "shield", "shopping-bag", "star",
  "sun", "tag", "terminal", "thermometer", "train", "trash", "trending-up", "upload",
  "user", "utensils", "wind", "x", "zap",
];

describe("A2UI 图标适配注册表", () => {
  it("键集合与契约白名单完全一致（新增/删改语义键必须双侧同步）", () => {
    expect(Object.keys(A2UI_ICONS).sort()).toEqual([...EXPECTED_ICON_NAMES].sort());
  });

  it("每个键都渲染出真实 svg（导出名写错会在此暴露，而不是静默消失）", () => {
    for (const [name, entry] of Object.entries(A2UI_ICONS)) {
      expect(entry.export, `${name} 缺导出名`).toMatch(/\S/);
      const html = renderToStaticMarkup(createElement(entry.Comp, { className: "h-4 w-4" }));
      expect(html, `${name} 未渲染出 svg`).toContain("<svg");
    }
  });

  it("lucide 回退必须写明理由", () => {
    for (const [name, entry] of Object.entries(A2UI_ICONS)) {
      if (entry.lib === "lucide") expect(entry.note, `${name} 缺回退理由`).toBeTruthy();
    }
  });

  it("未知名字返回 undefined，由渲染层给可解释占位", () => {
    expect(resolveA2uiIcon("no-such-icon")).toBeUndefined();
    expect(resolveA2uiIcon(undefined)).toBeUndefined();
    expect(resolveA2uiIcon(42)).toBeUndefined();
  });
});
