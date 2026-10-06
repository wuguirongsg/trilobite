# A2UI · R2 图标适配 Radix Icons（2026-10-06）

状态：**implemented（程序化证据完整）**。R2 = [Radix 综合改造方案](../design/2026-10-05-a2ui-radix-integrated-renovation-plan.md)
§5 的落地切片（需求 REQ-68 / 任务 R2-1~3）。

## 改了什么

A2UI 图标白名单原先把 `lucide-react` 直接写在各组件里。现在收敛到**唯一入口**
`ui/src/components/a2ui/icons.ts`：

- `A2UI_ICONS`：语义名 → `{ lib, export, note?, Comp }`，44 键逐一显式记录来源库与导出名。
- `resolveA2uiIcon(name)`：组件只经它取图标；未知名字返回 `undefined`，由渲染层给可解释占位。
- 组件侧改动：`primitives.tsx`（`A2uiGlyph` / `A2uiIcon` / `A2uiButton`）与 `editorial.tsx`
  （资讯「阅读原文」外链图标）不再直连任何图标库。

不变量保持：**模型侧仍只见 sidecar `catalog.py` 的 44 个语义名白名单**，看不到底层用哪套库；
A2UI JSON 契约、catalogId、旧快照格式都没变。

## 44 键映射（38 Radix + 6 Lucide 回退）

| 语义键 | 来源 | 导出名 | 说明 |
|---|---|---|---|
| `check` | radix | `CheckIcon` | 语义等价 |
| `x` | radix | `Cross2Icon` | 语义等价 |
| `plus` | radix | `PlusIcon` | 语义等价 |
| `minus` | radix | `MinusIcon` | 语义等价 |
| `search` | radix | `MagnifyingGlassIcon` | 语义等价 |
| `settings` | radix | `GearIcon` | 语义等价 |
| `user` | radix | `PersonIcon` | 语义等价 |
| `star` | radix | `StarIcon` | 语义等价 |
| `heart` | radix | `HeartIcon` | 语义等价 |
| `info` | radix | `InfoCircledIcon` | 语义等价 |
| `calendar` | radix | `CalendarIcon` | 语义等价 |
| `clock` | radix | `ClockIcon` | 语义等价 |
| `file` | radix | `FileIcon` | 语义等价 |
| `mail` | radix | `EnvelopeClosedIcon` | 语义等价 |
| `phone` | radix | `MobileIcon` | 语义等价 |
| `play` | radix | `PlayIcon` | 语义等价 |
| `pause` | radix | `PauseIcon` | 语义等价 |
| `refresh-cw` | radix | `ReloadIcon` | 语义等价 |
| `download` | radix | `DownloadIcon` | 语义等价 |
| `upload` | radix | `UploadIcon` | 语义等价 |
| `edit` | radix | `Pencil1Icon` | 语义等价 |
| `trash` | radix | `TrashIcon` | 语义等价 |
| `copy` | radix | `CopyIcon` | 语义等价 |
| `list` | radix | `ListBulletIcon` | 语义等价 |
| `external-link` | radix | `ExternalLinkIcon` | 语义等价 |
| `arrow-right` | radix | `ArrowRightIcon` | 语义等价 |
| `arrow-left` | radix | `ArrowLeftIcon` | 语义等价 |
| `chevron-down` | radix | `ChevronDownIcon` | 语义等价 |
| `chevron-right` | radix | `ChevronRightIcon` | 语义等价 |
| `sun` | radix | `SunIcon` | 语义等价 |
| `moon` | radix | `MoonIcon` | 语义等价 |
| `code` | radix | `CodeIcon` | 语义等价 |
| `lock` | radix | `LockClosedIcon` | 语义等价 |
| `link` | radix | `Link2Icon` | 语义等价 |
| `send` | radix | `PaperPlaneIcon` | 语义等价 |
| `share` | radix | `Share1Icon` | 语义等价 |
| `zap` | radix | `LightningBoltIcon` | 语义等价 |
| `eye` | radix | `EyeOpenIcon` | 语义等价 |
| `book` | lucide | `Book` | Radix 只有 `BookmarkIcon`（书签），不是书 |
| `folder` | lucide | `Folder` | Radix Icons 无文件夹图标 |
| `map-pin` | lucide | `MapPin` | Radix 只有图钉/别针，不是定位标 |
| `shield` | lucide | `Shield` | Radix Icons 无盾牌图标 |
| `tag` | lucide | `Tag` | Radix Icons 无标签图标 |
| `terminal` | lucide | `Terminal` | Radix Icons 无终端图标 |

## 体积增量（vs R0 基线，`npm run build`）

| 指标 | R0 | R2 | 增量 |
|---|---:|---:|---:|
| dist CSS 合计 | 311,128 B | 311,128 B | 0 |
| A2UI 相关 CSS（`App-*.css`） | 86,647 B | 86,647 B | 0 |
| dist JS 合计 | 27,730,402 B | 27,771,705 B | **+41,303 B** |
| A2UI 渲染器所在共享 chunk | 959,715 B（gzip 287,989） | 997,158 B（gzip 300,976） | **+37,443 B（gzip +12,987）** |

图标是 SVG 组件，进 JS 不进 CSS，所以 CSS 不变。**注意**：现在应用同时带两套图标库
（A2UI 用 Radix，其余页面仍用 Lucide），增量主要就是新增的 38 个 Radix 图标。

## 证据

- `npx tsc --noEmit` 无错；`npx vitest run` **49 文件 364 项全过**（R0 时为 48/360）。
- 新增 `ui/src/components/a2ui/icons.test.ts`（4 项）：键集合与契约白名单一致、**每个键真渲染出 `<svg>`**、
  lucide 回退必须写理由、未知名字返回 `undefined`。- 新增 sidecar 契约测试 `test_frontend_icon_registry_matches_whitelist`：直接读前端 `icons.ts` 与
  `ICON_NAMES` 互校（`tests/test_a2ui_contract.py` 51 项通过），漂移会导致「契约允许但界面空占位」，故必须钉住。
- `npm run build` 成功（30.3s）。
- 真机 DOM 核对（干净 dev server + 本机 Chromium）：news 样本 8 个 `<svg>` **全部为 Radix**
  （`width=15`、无 `stroke`），无 lucide；页面渲染正常，外链小图标为 Radix `ExternalLinkIcon`。
  截图见 `docs/testing/assets/2026-10-06-a2ui-radix-icons/`。
- 无障碍：`A2uiGlyph` 与按钮内图标均 `aria-hidden`；资讯外链的 `<a>` 有 `aria-label`；
  未知图标给 `?` 占位 + `title`，不白屏。当前**不存在**无文字的独立可操作图标元素。

## 未验证 / 需要你判断

1. **视觉字重一致性**：Radix 是 15×15 网格、lucide 是 24×24 描边。A2UI 内部混用两套，
   且 A2UI 与"应用其余部分（仍全 lucide）"也不同源。真实观感是否可接受，需要你在重启后的应用里看一眼。
2. **真实 Agent 生成**未跑（R2 只做组件切片；生成链路归 R4/R5）。
3. 你本机正在跑的 `dev:no-watch` **缓存了改动前的模块**，需要重启才看得到 R2（`no-watch` 关闭文件监听，
   连续编辑只会命中第一批）。生产构建产物不受影响。
