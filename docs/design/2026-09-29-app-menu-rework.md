# 应用菜单信息架构重规划（标题栏 + macOS 原生菜单）

- 日期：2026-09-29
- 分支：`feat/app-menu-rework`
- 范围：**应用菜单**（Windows/Linux 标题栏自定义菜单 + macOS 原生菜单栏）。左侧栏导航不在本次范围。
- 状态：已实施，待实机验收

## 1. 问题

菜单内容大量继承自 inknote，与 Trilobite 现有产品面（工作区 / Gallery / 项目空间 / Agent / Git）不匹配。

### 1.1 遗留项与死项（改动前）

| 位置 | 问题 |
| --- | --- |
| `ui/src/appMenu.ts` `Trilobite` 段 | 「搜索笔记」是 note 语义遗留 |
| `ui/src/appMenu.ts` 文件段 | 「快速录入」「提交更改」「同步」——Git 动作错放在文件段 |
| `ui/src/appMenu.ts` 查看段 | 7 项与左侧栏主导航重复；「伙伴智能体」为硬编码中文，未走 i18n；缺「项目空间」 |
| `ui/src/appMenu.ts` 帮助段 | 「关于 Trilobite」与 `Trilobite` 段重复，且两处 `action` 都是 `open-settings` → 打开设置首页，产品内并无「关于」页 |
| `src-tauri/src/lib.rs` `setup_app_menu` | 含「新建笔记」「新建文件夹」「提纲 / 缩览 / 历史」等 note 遗留项；「笔记」子菜单对应右栏已随 Note 域退场删除；`new-note`/`new-folder`/`toggle-right-panel` 无前端处理分支 → **点击无反应（死项）** |

### 1.2 结构性问题

1. **两份菜单定义并存**：前端 `appMenu.ts` 与 Rust `setup_app_menu` 各写一套，内容已不一致（Rust 有编辑/笔记段，前端没有）。
2. **平台渲染路径不同**：`ui/src/utils/platform.ts` 的 `shouldShowWindowMenu = platform !== "macos"` ——
   - Windows / Linux：标题栏自定义菜单是唯一菜单；
   - macOS：前端不渲染该菜单，走 Rust 原生菜单栏。
   因此**只改前端等于只修 Win/Linux**。

## 2. 决策

| # | 决策 | 理由 |
| --- | --- | --- |
| D1 | 菜单收敛为四段：`Trilobite` / `编辑` / `查看` / `窗口` | 只保留"应用级动作 + 视图切换 + 窗口控制"三类职责 |
| D2 | 删除「文件」段 | 去掉快速录入与 Git 动作后该段已无真实文件级动作（新建/打开/保存均不存在） |
| D3 | 删除「笔记」子菜单 | 右栏与 Note 域已退场，对应菜单项是死项 |
| D4 | 删除「帮助」段 | 唯一项「关于」并入应用段，避免重复入口 |
| D5 | 「关于 Trilobite」→ `open-settings-about`，切到设置「关于」页 | 修掉"关于打开设置首页"的行为缺陷（`useUiStore.setSettingsTab("about")`） |
| D6 | Git 动作（提交更改 / 同步）移出菜单 | 语义错位；入口已在标题栏同步按钮与 Git 视图内 |
| D7 | 「快速录入」移出应用菜单 | 托盘菜单仍保留该入口（`src-tauri/src/lib.rs` 托盘 `quick-capture`），功能不失联 |
| D8 | 查看段新增「项目空间」，与左侧栏对齐；「AI 助手」改名「Agent 面板」 | 菜单缺项目空间；「AI 助手」与「查看→Agent」易混 |
| D9 | 窗口段新增「最小化」「最大化 / 还原」 | 原窗口段只有「隐藏到托盘」 |
| D10 | 命名统一：搜索笔记→在工作区中搜索；`menu.projects` 项目→项目空间；伙伴智能体走 i18n（`menu.companion`） | 去掉 note 语义与硬编码文案 |
| D11 | 菜单项 id 必须等于 `AppMenuAction`（单一契约） | macOS 原生菜单 id 经 `app-menu-action` 事件回前端分发，靠约定而非文档同步 |
| D12 | 清理 11 个死 i18n 键：`file`/`help`/`note`/`new_note`/`new_folder`/`quick_capture`/`commit`/`sync`/`capture`/`right_panel`/`find_in_page` | 已核对全仓零引用 |

### 2.1 最终菜单

| 段 | 项（动作） |
| --- | --- |
| **Trilobite** | 关于 Trilobite（`open-settings-about`）、设置（`open-settings`，`Ctrl/Cmd+,`）、退出 Trilobite（`quit`，`Ctrl/Cmd+Q`） |
| **编辑** | 在工作区中搜索（`search`，`Ctrl/Cmd+K`）；macOS 原生菜单另含系统 撤销/重做/剪切/复制/粘贴/全选 |
| **查看** | 工作区、Gallery、项目空间、Agent、伙伴智能体、Git、Agent 面板（`toggle-agent-panel`） |
| **窗口** | 最小化（`minimize-window`）、最大化 / 还原（`toggle-maximize-window`）、隐藏到托盘（`hide-window`） |

### 2.2 被否方案

- **只改前端**：macOS 仍走 Rust 原生菜单，旧项继续存在。（用户明确要求两端都改）
- **保留「文件」段塞入 Git 动作**：语义错位，且与标题栏同步按钮重复。
- **前端也放系统编辑项**：需依赖已废弃的 `document.execCommand`；WebView 原生快捷键已覆盖，故仅 macOS 原生菜单使用系统预定义项。
- **同批彻底下线快速录入窗口**：超出"菜单重规划"范围，且托盘仍有入口。遗留为独立待决项。

## 3. 实施

| 文件 | 改动 |
| --- | --- |
| `ui/src/appMenu.ts` | `AppMenuAction` 收敛（新增 `open-projects`/`open-settings-about`/`minimize-window`/`toggle-maximize-window`，移除 `commit`/`sync`/`quick-capture`）；`getAppMenu` 重写为四段；删除失去引用的 `shiftedShortcut` |
| `ui/src/components/AppTitleBar.tsx` | `runAction` 增补新动作（含关于页跳转、最小化/最大化），移除已删动作分支；store 解构补 `setSettingsTab` |
| `ui/src/App.tsx` | `app-menu-action` 分发同步（macOS 原生菜单路径），移除已删动作分支 |
| `ui/src/i18n/locales/zh-CN.json`、`en-US.json` | `menu` 块按新结构重写，含新增 `companion`/`minimize`/`maximize` |
| `src-tauri/src/lib.rs` | `setup_app_menu` 重写为四段；`on_menu_event` 增加 `minimize-window`/`toggle-maximize-window` 直接操作主窗口，移除失效的 `help-about`、`quick-capture` 分支；托盘菜单不动 |

## 4. 验收标准

1. `pnpm --dir ui exec tsc --noEmit` 通过。
2. `pnpm run build`（tsc + vite build）通过。
3. `cargo check --manifest-path src-tauri/Cargo.toml` 通过。
4. 全仓无 `new-note` / `new-folder` / `toggle-right-panel` / `help-about` 与已删 i18n 菜单键的引用。
5. Win/Linux 实机：标题栏菜单为四段，逐项可点且行为正确（尤其"关于"进设置-关于页）。
6. macOS 实机：原生菜单栏为同样四段（若有环境）。

## 5. 未覆盖 / 待决

- 实机点测（需运行应用）——由用户确认。
- 快速录入的键盘快捷键 `Ctrl+Shift+Space` 随菜单项一并消失，现仅托盘入口；是否彻底下线该功能待决。
- 标题栏品牌徽标版本号硬编码 `OS 0.4.2`，与 `src-tauri/tauri.conf.json` 的 `0.1.0` 不一致；本次未改，另立需求。
