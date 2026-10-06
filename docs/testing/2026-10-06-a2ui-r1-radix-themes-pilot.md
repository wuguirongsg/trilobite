# A2UI · R1 Radix Themes 生产接入试点（隔离 / 污染 / 成本 / Portal）

状态：**pilot 完成，结论 = 回退（Themes 不进生产入口）**。方案 §3 的 fallback 生效：
保留 Radix Primitives + A2UI 自有令牌与配方，Themes 继续留在 devDependency。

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

---

## 2. 结论：回退

### 2.1 隔离：**没通过**

| 观测点 | 关闭试点 | 打开试点 | 判定 |
|---|---|---|---|
| `:root` 上的自定义属性数（CSSOM 实测） | 89 | **981（浅）/ 1021（暗）** | +892 / +932 个变量落在应用根节点 |
| 外壳代理差异元素数（surface 之外 17 个元素逐项比对） | — | 浅色 **0 处**；暗色 **1 处** | 暗色下有真实污染 |
| `<html>` 计算 `color-scheme` | `normal` | `dark` | UA 表单控件/滚动条渲染被全局切换 |
| 壳层原生 `<input class="border">` 背景 | `rgb(255,255,255)` | `rgb(59,59,59)` | 用户可见的外观变化 |

污染路径可精确定位到 Themes 的这条规则——它靠 `:has()` 逃出 `.radix-themes` 作用域命中根节点：

```css
.radix-themes:where(.dark, .dark-theme),
:root:where(:has(.radix-themes[data-is-root-theme='true']:where(.dark, .dark-theme))) {
  color-scheme: dark;
}
```

**正面结论（同样是实测）**：污染面**只**来自变量与 `color-scheme`。
- Themes 的元素级 reset 全部在 `.rt-reset:where(...)` 作用域内，没有裸 `body/strong/code/…` 规则；
- 应用未使用任何 `rt-*`、`-rt-r-*`、`data-accent-color`；
- 89 个自有 root 变量与 Themes 的 892 个**零重名**（应用用 `--ink-*`/`--a2ui-*`）；
- `::-webkit-scrollbar-*` 规则也都在 `.rt-TextAreaInput` 等组件作用域内。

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

### 2.6 收益：没有可测收益

试点里没有一项指标变好：构件形制仍由 A2UI 自有 CSS 决定（R3-1~R3-4 刚补齐），
标题/正文/边界对比度全面下降或持平；场景构图问题本来就归 R4 模板，与 Themes 无关。

---

## 3. 触发再评估的条件（把这条写死，避免以后凭印象重开）

三条**同时**成立才值得再开一次 R1：

1. 团队愿意把 `--ink-primary` 拆成 fill / text 两个角色，并改完 14 处调用 + 重跑 10 包 × 明暗门禁；
2. Themes 能提供**只含 tokens 或按组件引入**的产物（当前单文件 `styles.css` 812,667 B，
   打包后 713,019 B）——或者我们只打算用它的色阶、不用它的组件 CSS；
3. `:has()` 那两条 `color-scheme` 规则能被隔离掉，或者团队明确接受「暗色下全应用原生控件跟着变暗」。

补充：即使三条都成立，R3 已经用自有 CSS 交付了表格/按钮/选择组/页签的形制，
届时需要重新论证「换库」相对「继续维护自有 CSS」的净收益。

---

## 4. 保留物

- 试点代码：`ui/src/components/a2ui/radixThemesPilot.{tsx,css}`（默认关闭）+ `A2uiSurface.tsx` 的开关；
- 隔离测量页：`dev/a2ui-baseline.tsx` 的 `?shell=1` 外壳代理；
- Portal 探针：`ui/r1-portal-probe.html` + `ui/dev/r1-portal-probe.tsx`；
- 量测脚本：`tmp/r1_probe.py`（`tmp/` 不入库）；
- 截图：`assets/2026-10-06-a2ui-r1-radix-themes/`。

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
python3 tmp/r1_probe.py --out <dir> --port <off> --tag off --samples r3form,r3chips,r3choice,task
python3 tmp/r1_probe.py --out <dir> --port <on>  --tag on  --samples r3form,r3chips,r3choice,task
```

口径提醒：本试点的结论只覆盖**「`<Theme>` + 完整 `--ink-*` 变量桥接」这一种接入形态**。
它没有测「只用 Themes 的色阶、不引入 components.css」的形态（那属于 §3 条件 2）——
如果以后要走那条路，需要一次新的、范围更窄的试点。
