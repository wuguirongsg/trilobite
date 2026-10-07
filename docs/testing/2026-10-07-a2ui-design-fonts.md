# A2UI 自带设计字体（四套 Latin 可变字体 + 按风格档配对）

状态：**implemented**。用户问「生成的 UI 卡片能不能换成一些有设计感的字体？」——
本切片回答并落地。开关仍挂在 `A2UI_FORM_FLAGS.typography`（`data-a2ui-typography="on"`）。

---

## 1. 先讲清为什么"改字体名"没用

上一轮已经量过：**实机没有安装这些设计字体**。CSS 里写 `font-family: Inter` 会**静默回退**——
本机 `Inter` 与 `"PingFang SC"` 的拉丁宽度都是 190.08，字形根本没换。
所以"有设计感的字体"只有一个解法：**把字体文件带上**。

只带 **Latin 子集**（不含 CJK）：
- 每套 22–58 KB、四套共 **169,032 B**；
- 中文继续回退系统字（PingFang SC / 微软雅黑 / Noto Sans SC / 宋体），避免随包几 MB 的 CJK 字库；
- 全部是**可变字体**（一个文件覆盖整段字重轴），来源 `@fontsource-variable`，许可 **SIL OFL 1.1**
  （许可全文随包放在 `ui/src/assets/fonts/*-LICENSE.txt`）。

| 字体 | 文件 | 体积 | 字重轴 |
|---|---|---|---|
| Inter | `inter-latin.woff2` | 48,256 B | 100–900 |
| Newsreader | `newsreader-latin.woff2` | 58,084 B | 200–800 |
| Space Grotesk | `space-grotesk-latin.woff2` | 22,288 B | 300–700 |
| JetBrains Mono | `jetbrains-mono-latin.woff2` | 40,404 B | 100–800 |

实现：`ui/src/components/a2ui/themes/fonts.css`（`@font-face`，`font-display: swap`）
由 `A2uiSurface.tsx` 引入，随 A2UI 渲染器进产物。

---

## 2. 十套主题包 → 四种风格档 → 四套配对

| 风格档（主题包） | 标题 | 正文 | 元信息/数字 |
|---|---|---|---|
| neutral（neutral / nature / calm） | Inter | Inter | Inter |
| editorial（editorial / serious / premium） | **Newsreader**（衬线）+ 中文 Songti SC | Inter | Inter |
| technical（technical / urgent） | Inter（不带等宽，按上一轮决定） | Inter | **JetBrains Mono** |
| playful（playful / celebratory） | **Space Grotesk**（几何） | Inter | Inter |

---

## 3. 实测证据（CDP 直接问浏览器"这段文字用的哪个字体"）

`CSS.getPlatformFontsForNode` 的结果（比 `document.fonts.check()` 可靠——后者对缺失字体也返回 true）：

| 风格档 · 区块标题 | 拉丁实际字体 | 中文实际字体 |
|---|---|---|
| neutral | **Inter**（随包，`isCustomFont: true`） | PingFang SC |
| editorial | **Newsreader**（随包） | **Songti SC**（宋体，衬线配对成功） |
| playful | **Space Grotesk**（随包） | PingFang SC |
| technical | Inter（标题）+ JetBrains Mono（元信息） | PingFang SC |

其余实测：

- **按需加载**：每个风格档只拉自己用到的字体——neutral 只加载 Inter；editorial 加载 Inter + Newsreader；
  technical 加载 Inter + JetBrains Mono；playful 加载 Inter + Space Grotesk。未用到的保持 `unloaded`。
- **可变字重轴生效**：同一句话 Space Grotesk 300 → 130.63px、600 → 131.91px（宽度不同 = 不同实例）；
  Inter 400 → 125.19px、600 → 129.03px。
- **打包体积**：四套字体共 **169,032 B** 进 `dist/assets`；CSS 规则 +977 B（319,915 → 320,892 B）。
  （`dist` 里另有既有的 KaTeX 数学字体，非本次新增。）

截图：`assets/2026-10-07-a2ui-design-fonts/fonts-{neutral,editorial,technical,playful}.png`
（同一份内容分别以四个风格档渲染）。

---

## 4. 回退

字体随 A2UI 渲染器一起加载，**没有运行时开关**——回退方式是摘掉 `A2uiSurface.tsx` 里的
`import "./themes/fonts.css"`（同时不再需要那些文件）；度量层的回退仍是
`A2UI_FORM_FLAGS.typography = false`（字体栈一并回退到系统字体）。

---

## 5. 未做 / 边界

1. **中文不随包**：中文走系统字（macOS PingFang/Songti，Windows 雅黑/宋体，Linux Noto）。
   若要求三平台中文完全一致，需要随包 CJK 子集——体积从 165 KB 跳到数 MB，建议单独决策。
2. **未做字体子集化裁剪**：Latin 子集由 fontsource 预先切好；如果以后要带 CJK，
   需要按"常用字 + 动态子集"方案做，不能整包带上。
3. **应用外壳字体栈未动**：外壳仍是 `Space Grotesk / Inter` 打头（本机都没装，属空转）。
   是否把外壳也切到随包字体，是**全应用级**决定，影响面更大，已记 backlog。
4. 真实模型生成下的观感（模型选不同 themeId 时配对是否都好看）归 R5。
