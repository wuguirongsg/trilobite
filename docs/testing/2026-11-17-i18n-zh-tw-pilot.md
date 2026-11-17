# 繁体中文（zh-TW）多语言试点

- 日期：2026-11-17
- 需求：REQ-251
- 阶段：BUILD / 待验收
- 范围：**仅界面语言层**。不涉及语音链路（对话语言、ASR、TTS 音色），后者见
  `.harness/registry/decisions/2026-11-17-voice-internationalization.md`（proposed）。

## 目标

用一门与简体同源但字形/术语不同的语言，把「新增一门语言」的固定成本跑通一次，
使后续日/法/德/俄的增量收敛为「翻译 + 审校」，而不是每门都重做架构。

## 改动

| 文件 | 改动 |
| --- | --- |
| `ui/src/i18n/types.ts` | `Locale` 增加 `"zh-TW"` |
| `ui/src/i18n/detector.ts` | 中文简繁分流：`hant/tw/hk/mo` → 繁中，其余 `zh*` → 简中；`SUPPORTED_LOCALES` 增繁中；新增 `isLocale` 校验 localStorage 值；`navigator.language` 补 undefined 容错 |
| `ui/src/i18n/index.ts` | 字典改为 store 内的 `dicts`；新增 `loadLocale()` 按需加载通道（动态 `import()`）；`t()` 在目标语言未就绪时兜底简中而非返回 key；`assertKeyCoverage` 改为遍历所有静态语言 |
| `ui/src/i18n/locales/zh-TW.json` | 新增，3176 key 与 zh-CN 一一对应 |
| `ui/src/components/settings/SettingsAppearanceTab.tsx` | 语言分段控件加「繁體中文」 |
| `ui/src/i18n/i18n.test.ts` | 新增 10 个用例：简繁检测、回退、持久化优先级、按需加载、并发复用、key 全覆盖 |

现有 zh-CN / en-US 仍是静态 import，行为与既有测试不变；只有新语言走分包。

### 语言包生成方式

`zh-TW.json` 由 zh-CN 生成，非人工翻译：

1. 系统 ICU（`CFStringTransform` 的 `Simplified-Traditional`）做字形转换；
2. 30 条高频术语定向替换（设定/檔案/資料/預設/搜尋/專案/訊息/影片…），长词优先；
3. key 顺序与 zh-CN 一致，便于逐条对照审校。

**这是机器初稿**：术语与语气未经母语者审校，例如「当前」仍为简中习惯（台湾多用
「目前」）、「视频→影片」以外的多媒体用语未逐条复核。正式发布前需要人工过一遍。

## 证据

| 项 | 结果 |
| --- | --- |
| `tsc --noEmit` | 通过 |
| 新增 i18n 测试 | 10/10 通过 |
| 全量前端测试 | 1150 passed / 1 failed |
| 生产构建 | 通过，`dist/assets/zh-TW-*.js` = 138 KB 独立 chunk |
| 分包验证 | 「專案空間」只出现在该 chunk，主 bundle 不含 |

### 关于那 1 个失败

`src/components/sidebar/ProjectSwitcher.test.tsx` 在 `localStorage.getItem` 处报
`Cannot read properties of undefined`。已用 `git stash` 还原本次改动后复跑，**同样失败**，
属既有问题（该测试标注 `@vitest-environment jsdom`，运行在 Node v26，jsdom 的
`localStorage` 未生效），与本次改动无关，未在本轮修。

## 未验证

- 真实应用界面里目视确认三语切换与刷新保持（仅用单元测试覆盖逻辑）。
- 繁中文案的母语审校。
- 德语/俄语长词撑破按钮与 Tab 的布局风险（本次未引入这些语言）。
- 复数规则：当前 `interpolate` 只做 `{{var}}` 替换，无 `Intl.PluralRules`；
  法/德/俄需要复数形式，繁中不需要，故本次未引入。

## 后续

1. 繁中审校后替换机器初稿（只改 JSON，不动代码）。
2. 若确认要多语言，把 zh-CN/en-US 也迁到 `loadLocale`，让首屏只带一门语言，
   届时需同步调整依赖静态字典的测试。
3. 日/法/德按同一流程接入；俄语需先补复数机制与语音音色能力。
