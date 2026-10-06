# A2UI · R1 Radix Themes 生产接入试点（隔离 / 污染 / 成本 / Portal）

状态：**pilot 完成，结论 = 回退（Themes 不进生产入口）**。方案 §3 的 fallback 生效：
保留 Radix Primitives + A2UI 自有令牌与配方，Themes 继续留在 devDependency。

> **修正记录（2026-10-06 23:0x）**：本文件第一版把「隔离不过」列为硬结论，其中两条其实是我
> **接法有误**：`@radix-ui/themes@3.3.0` 导出的 `Theme` 内部强制 `isRoot: true`，于是包裹层被加上
> `min-height: 100vh`（每块生成界面在文档流里预留一整屏空白），并让 `:root:where(:has(…))` 命中
> `<html>`、把 `color-scheme` 改成 dark（全应用原生控件跟着变暗）。该属性**不在公开 API 里**
> （类型上已确认），只能用 CSS 抵消；抵消后 **app shell 差异归零**。对比度与成本两条结论不受影响。
> 最终判定依据因此改为「对比度结构性不过 + 成本不划算 + 需要 CSS 对抗库默认行为」，而不是「隔离不可能」。

试点代码保留在树里但**默认关闭**（`VITE_A2UI_RADIX_THEMES=1` 才加载），关闭时产物零字节，
用于后续复现与再评估。

---

## 1. 试点做了什么（可复现）

| 项 | 内容 |
|---|---|
| 开关 | 构建期读 `import.meta.env.VITE_A2UI_RADIX_THEMES`，默认关闭。打开时 surface 被 `<Theme>` 包住，Themes 的 CSS/JS 作为独立 lazy chunk 加载；关闭时**连 chunk 都不生成**（见 §5 已验证） |
| 接入点 | `ui/src/components/a2ui/radixThemesPilot.tsx`（`<Theme>`）+ `radixThemesPilot.css`（变量桥接），只由 `A2uiSurface.tsx` 动态 import |
| 试点范围 | 只接两个代表包：`neutral` → accent `grass` / gray `sage`；`technical` → accent `blue` / gray `slate`（灰阶按包本身色偏选）。其余 8 包原样走自有配方，不做半套映射 |
| appearance / radius / scaling | appearance 跟随 `themeStore.resolved`；radius `medium`、scaling `100%`（方案明确 95% 只是候选） |
| 变量桥接 | A2UI 实际消费的 **16 个 `--ink-*` 角色**全部映射到 Themes 色阶：step 9 实色填充、`accent-contrast` 压在其上的文字、step 4 淡底、step 12 深底文字、step 11/12 文字、step 3–5 表面阶梯、step 6/8 边界、`red-9` 错误色 |
| 隔离测量页 | `dev/a2ui-baseline.tsx?shell=1` 在 surface **外面**渲染「应用外壳代理」：`app-titlebar`、`agent-md` 的 p/strong/em/code/kbd/small/blockquote/dl、带 `border` 的 input 与 button——全部用真实应用类名，任何全局污染都会在计算样式里露出来 |
| 绕行 | `Theme` 的根主题副作用（`min-height: 100vh` + `:has()` 改 `<html>` 的 `color-scheme`）无法用属性关闭，改用 CSS 抵消（`radixThemesPilot.css` 顶部两条），等价于手工模拟 `isRoot=false` |

---

## 2. 结论：回退

### 2.1 隔离：**抵消根副作用之后通过**（第一版曾误判为不过）

| 观测点 | 关闭试点 | 打开试点（最终版） | 判定 |
|---|---|---|---|
| 外壳代理差异元素数（surface 之外 17 个元素逐项比对） | — | 浅色 **0 处** / 暗色 **0 处**（8 个视图全为 0） | 通过 |
| `<html>` 计算 `color-scheme` | `normal` | `normal` | 通过（绕行后） |
| 壳层原生 `<input class="border">` 背景 | `rgb(255,255,255)` | `rgb(255,255,255)` | 通过（绕行后） |
| 包裹层高度（`min-height` 副作用） | — | 753px（未绕行时是 **1500px = 一整屏**） | 通过（绕行后） |
| `:root` 上的自定义属性数（CSSOM 实测） | 89 | **981（浅）/ 1021（暗）** | 见下 |

**第一版误判的两条**（都来自 `isRoot` 默认值，不是 Themes 的必然代价）：

- 包裹层被加上 `.radix-themes:where([data-is-root-theme="true"]) { min-height: 100vh }`
  → 每块生成界面在文档流里预留一整屏空白（实测文档高 1500 → 1750）。
- `:root:where(:has(.radix-themes[data-is-root-theme='true']:where(.dark, .dark-theme))) { color-scheme: dark }`
  靠 `:has()` 逃出作用域命中 `<html>` → 暗色下**全应用原生输入框**背景由白变 `rgb(59,59,59)`。

`@radix-ui/themes@3.3.0` 的公开 `Theme` **强制 `isRoot: true`**（`dist/cjs/components/theme.js` 里
`ThemeRoot` 写死），类型上也没有 `isRoot` 属性；要把它当页面子树用，只能用 CSS 抵消上面两条。
**这本身是一条成本**：接入方必须与库的默认行为对抗，且随版本升级需要重新核对。

**剩余污染是惰性的**：`:root` 上多出 892/932 个变量，但
- 应用未使用任何 `rt-*`/`-rt-r-*`/`data-accent-color`；
- Themes 的元素级 reset 全在 `.rt-reset:where(...)` 内，没有裸 `body/strong/code/…` 规则；
- 89 个自有 root 变量与 Themes 的 892 个**零重名**；
- 8 个视图的外壳指纹**全部零差异**。
所以它是「变量表变脏」，不是「外观被改」。真正需要接受的只有体积与维护语义。

### 2.2 对比度：**没通过**（项目自己的门禁：正文 ≥4.5:1、信息边界 ≥3:1）

桥接用 step 9 作填充档（Themes 官方对填充的建议档）：

| 观测点 | 关闭试点 | 打开试点（step 9） | 判定 |
|---|---|---|---|
| 正文 / 元信息（浅） | 9.41 | 5.79 | 仍过 4.5，但显著下降 |
| 正文 / 元信息（暗） | 11.3 | 9.06 | 仍过 |
| **主按钮文字（浅 / 暗）** | 8.59 / 7.74 | **3.26 / 3.26** | **不过 4.5** |
| **激活页签文字（浅）** | 8.59 | **3.18** | **不过 4.5** |
| **表头线（浅）** | 4.48 | **1.86** | **不过 3:1** |
| 表头线（暗） | 6.05 | 3.01 | 擦线 |

### 2.3 为什么换一个 step 也救不回来：角色重载

A2UI 的 `--ink-primary` **一个角色同时承担两件事**：实色填充（主按钮底色）与文字色（外框按钮文字、页签激活色、链接）。Themes 的色阶把这两件事分开（step 9 填充 / step 11 文字），因此单一取值不可能两边都过——A/B 实测：

| `--ink-primary` 取值 | 主按钮文字（浅 / 暗） | 激活页签文字（浅 / 暗） |
|---|---|---|
| `var(--accent-9)`（填充档） | **3.26 / 3.26** ✗ | **3.18** / 5.78 ✗ |
| `var(--accent-11)`（文字档） | 4.77 / **2.10** ✗ | 4.65 / 8.97 |

要两边都过，必须先把 `--ink-primary` 拆成 fill / text 两个角色，并改掉 A2UI 内 14 处调用点，
再对 10 包 × 明暗重跑对比度门禁。那已经不是「接入一个主题库」，而是重做 A2UI 自己的令牌层
（方案 §3 早就写了这句：「不能把 `--ink-primary` 只赋给 `--accent-9` 就宣称整套主题一致」）。

### 2.4 Portal：**通过**（试点里唯一没有任何问题的项）

方案 §3 要求审查弹出层。实测（`ui/r1-portal-probe.html` + Themes `Select`，默认展开）：

- 弹层挂载链：`body > div > div.radix-themes.light > .rt-SelectContent`——确实 portal 到了 `body` 下，
  但 **Themes 自带 portal 容器并重新套上 `.radix-themes`**；
- 弹层内 `--accent-9`、`--gray-12`、`--scaling` 全部可解析，与 Theme 内元素完全一致，**不丢主题**。

### 2.5 成本

| 项 | 数值 |
|---|---|
| 试点 CSS（独立 lazy chunk） | **+713,019 B**（gzip 82,219 B） |
| 试点 JS | +7,469 B |
| 对照：A2UI 全部自有 CSS | 86,647 B（R0 口径）→ Themes 是它的 **8.2 倍** |
| dist CSS 合计 | 316,217 B → 1,029,236 B（**+225%**） |
| 开关关闭时 | **零字节**（见 §5，构建产物中无任何 Themes 标记） |
| 额外维护成本 | 必须用 CSS 对抗 `Theme` 的根主题默认行为（§2.1），升级 Themes 时需重新核对 |

### 2.6 收益：没有可测收益

试点里没有一项指标变好：构件形制仍由 A2UI 自有 CSS 决定（R3-1~R3-4 刚补齐），
标题/正文/边界对比度全面下降或持平；场景构图问题本来就归 R4 模板，与 Themes 无关。

### 2.7 判定

**回退。** 隔离在绕行之后可以做到「app shell 零差异」，Portal 也不成问题；真正卡住的是：

1. **对比度结构性不过**——`--ink-primary` 一个角色兼作填充与文字，Themes 的 step 9 / 11 两档
   都无法同时满足浅暗两侧（§2.3），要过就得先重构我们自己的令牌层；
2. **成本与收益不成比例**——713 KB CSS（自有 CSS 的 8.2 倍）换来的指标是 0 改善；
3. **需要与库的默认行为对抗**——`isRoot` 不可关闭，只能用 CSS 抵消。

即：这不是「Themes 不好」，而是**在 A2UI 当前的令牌语义与体量约束下，接入它的净收益为负**。

---

## 3. 触发再评估的条件（把这条写死，避免以后凭印象重开）

三条**同时**成立才值得再开一次 R1：

1. 团队愿意把 `--ink-primary` 拆成 fill / text 两个角色，并改完 14 处调用 + 重跑 10 包 × 明暗门禁；
2. Themes 能提供**只含 tokens 或按组件引入**的产物（当前单文件 `styles.css` 812,667 B，
   打包后 713,019 B）——或者我们只打算用它的色阶、不用它的组件 CSS；
3. 接受用 CSS 抵消根主题默认行为（`min-height: 100vh` 与 `:has()` 的 `color-scheme`），
   并把它纳入升级核对清单。

补充：即使三条都成立，R3 已经用自有 CSS 交付了表格/按钮/选择组/页签的形制，
届时需要重新论证「换库」相对「继续维护自有 CSS」的净收益。

---

## 4. 保留物

- 试点代码：`ui/src/components/a2ui/radixThemesPilot.{tsx,css}`（默认关闭）+ `A2uiSurface.tsx` 的开关；
- 隔离测量页：`dev/a2ui-baseline.tsx` 的 `?shell=1` 外壳代理；
- Portal 探针：`ui/r1-portal-probe.html` + `ui/dev/r1-portal-probe.tsx`；
- 量测脚本：`tmp/r1_probe.py`（`tmp/` 不入库）；
- 截图与两份 probe JSON：`assets/2026-10-06-a2ui-r1-radix-themes/`
  （`off-*` / `on-*` = 第一版默认 `isRoot`；`on-fixed-*` = 抵消根副作用之后）；
- 对照图：同目录 `compare-*.png`（左关右开）与 `diff-*.png`（差异热图）。

---

## 5. 验证与复现

```bash
# 关闭（默认）：产物里不应出现任何 Themes 标记
cd ui && rm -rf dist && npm run build
#   实测：dist CSS 316,217 B / 3 文件；无 --gray-1: / radix-themes / rt-reset

# 打开：只用于测量，不写进任何 .env
VITE_A2UI_RADIX_THEMES=1 npm run build
#   实测：CSS 1,029,236 B（含 radixThemesPilot-*.css 713,019 B）；JS 27,510,424 B（+7,469）

# DOM 量测（两个 dev server：一个默认、一个带 VITE_A2UI_RADIX_THEMES=1）
python3 tmp/r1_probe.py --out <dir> --port <off> --tag off      --samples r3form,r3chips,r3choice,task
python3 tmp/r1_probe.py --out <dir> --port <on>  --tag on-fixed --samples r3form,r3chips,r3choice,task
```

**试点确实生效的直接证据**（供「有没有接上」这类复核）：

| 观测 | 关闭 | 打开 |
|---|---|---|
| DOM `.a2ui-radix-scope` | 不存在 | 存在 |
| surface 上 `--ink-primary` | `#00507d`（浅）/`#94ccff`（暗） | `#0090ff`（Themes accent-9，两模式同值） |
| 主按钮背景 | `rgb(0,80,125)` | `rgb(0,144,255)` |
| 整页截图明显变化像素占比 | — | 36%（表单样本）/ 47%（选择样本） |

口径提醒：本试点的结论只覆盖**「`<Theme>` + 完整 `--ink-*` 变量桥接」这一种接入形态**。
它没有测「只用 Themes 的色阶、不引入 components.css」的形态（那属于 §3 条件 2）——
如果以后要走那条路，需要一次新的、范围更窄的试点。
