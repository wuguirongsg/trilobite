# 品牌后缀 OS→SA 与三段式版本管理 — 验证记录（2026-11-02）

对应需求：REQ-BRAND-SA、REQ-SAS-VERSION；功能条目 `feat-brand-sa-suffix`、`feat-version-source-of-truth`（均为 `passes=false`，原因见文末）。

> 命名口径（用户 2026-11-02 澄清）：项目名保持 **Trilobite**，界面徽标由「Trilobite OS <版本>」改为「Trilobite SA <版本>」；**Super Agent System / 超级智能体系统** 是系统定位描述，不替换产品名。

## 改动范围

### 版本机制（新增）

| 文件 | 说明 |
|------|------|
| `version.json` | 唯一真源：`architecture/product/iteration`（交付时 0 / 4 / 3） |
| `scripts/version.mjs` | `show` / `sync` / `check` / `bump`，支持 `--root` 便于测试 |
| `scripts/test_version_management.py` | 11 项脚本行为测试（同步、幂等、漂移、三种 bump、非法真源） |
| `scripts/release_version.py` | 解析顺序改为 显式 → Git tag → `version.json` → `tauri.conf.json` |
| `scripts/test_release_version.py` | 8 项（新增真源优先、非法真源、仓库真源与 tauri 一致） |
| `ui/src/generated/version.ts` | 构建期常量（`APP_VERSION` 与三段） |
| `ui/src/lib/branding.ts` | 可见层品牌常量（Trilobite / Super Agent System / SA 徽标） |
| `package.json` | `version:show|sync|check|bump|bump:product|bump:architecture`、`test:version` |
| `ui/package.json` | `build` 前置 `node ../scripts/version.mjs check` |

### 派生位置（由 sync 写入）

`package.json`、`ui/package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`、`sidecar/pyproject.toml`、`ui/src/generated/version.ts`。
原先这些位置分别是 0.1.0 / 0.1.0 / 0.1.0 / 0.1.0 / 0.1.0，标题栏硬编码 `OS 0.4.2`，关于页读运行时 `getVersion()` 且显示「版本未知」。

### 可见品牌

- 标题栏：`Trilobite` + `OS 0.4.2` → `Trilobite` + `SA 0.4.3`（读编译期常量）。
- 设置-关于：标题 `Trilobite` + `Super Agent System`，eyebrow 为「超级智能体系统 · Super Agent System」，tagline 改为超级智能体定位；产品信息新增「版本构成：架构 0 · 产品 4 · 迭代 3」；数据位置与诊断提示去掉「笔记」语义；技术栈 Python 标注为 3.11+。
- 其他可见面：`ui/index.html`、`quick-capture.html`、`companion.html`、`browser.html` 标题；`tauri.conf.json` 三个窗口标题；`src-tauri/src/lib.rs` 的应用菜单（关于/退出/打开）、托盘菜单与 `set_title`。
- zh-CN / en-US `settings.about.*` 与 `nav.about` 同步更新。

**未改**：crate 名、`com.trilobite.agent` identifier、`~/.trilobite*` 数据目录、npm 包名、`productName`、`scripts/package_macos_app.py` 的 `APP_NAME`、`src-tauri/src/main.rs` 进程名。

## 验证命令与结果

| 命令 | 结果 |
|------|------|
| `python3 -m unittest scripts.test_release_version scripts.test_version_management -v` | 18 passed |
| `node scripts/version.mjs check` | `0.4.3 一致（真源 version.json）`，退出码 0 |
| `node scripts/version.mjs check`（改造前） | 退出码 1，列出 5 处 0.1.0 与 `version.ts` 缺失 |
| `node scripts/version.mjs bump` | `0.4.2 → 0.4.3`，6 个派生位置同步写入 |
| `cd ui && node_modules/.bin/tsc --noEmit` | 通过 |
| `cd ui && node_modules/.bin/vitest run src/lib/appVersion.test.ts` | 3 passed |
| i18n 键对齐（脚本比对 zh-CN / en-US） | 各 1610 键，无单向缺失；`settings.about` 26 键两侧一致 |
| `cd ui && npm run build` | 通过（构建前置版本检查通过，`built in ~53s`） |
| `cargo check -p tlb-tauri` | 通过（11 条既有 warning，无新增错误） |

## 未验证 / 待确认

1. **真机目视未做**：本轮未启动/刷新桌面窗口核对标题栏与关于页实际渲染（改动已进入 `ui/dist`，需重载 UI 或完整重启宿主）。
2. **Dock / 安装包名保持 Trilobite（已确认口径）**：`productName`、打包脚本 `APP_NAME`、进程名、crate 名、identifier 与 `~/.trilobite*` 数据目录均继续使用 Trilobite，属用户明确的命名决定，不列为待迁移项。若后续希望在 Dock / 安装包名上叠加 `SA` 后缀，需另行确认。

## 0.4.6 修正（2026-11-02 第二轮，用户澄清命名口径）

首轮把「系统定位是超级智能体（Super Agent System）」误解为「产品改名 SAS」，于是把品牌名整体替换成了 SAS。用户澄清：**项目名仍是 Trilobite，只有徽标后缀 `OS` → `SA`**。本轮还原内容：

| 位置 | 0.4.3（误） | 0.4.6（现行） |
|------|------------|--------------|
| `ui/src/lib/branding.ts` `APP_NAME` | `SAS` | `Trilobite` |
| 标题栏徽标 | `SAS` + `SA <版本>` | `Trilobite` + `SA <版本>` |
| 设置-关于名称 | `SAS` | `Trilobite`（eyebrow 保留「超级智能体系统 · Super Agent System」） |
| `nav.about` / tagline | 「关于 SAS」/「SAS 是通用超级智能体」 | 「关于 Trilobite」/「Trilobite 是通用超级智能体」 |
| 页面 title（4 个 HTML） | `SAS …` | `Trilobite …` |
| 宿主窗口标题（3 个）与菜单显示名 | `SAS` / 关于 SAS / 退出 SAS / 打开 SAS | `Trilobite` / 关于 Trilobite / 退出 Trilobite / 打开 Trilobite |
| 功能条目 id | `feat-sas-brand-visible` | `feat-brand-sa-suffix` |

保持不变：`APP_DISPLAY_SUBTITLE = 超级智能体系统`、`APP_FULL_NAME = Super Agent System`、`APP_BADGE_PREFIX = SA`、三段版本机制与全部派生位置。
3. **CI 未接入 `version:check`**：`.github/workflows/agent-tools.yml` 尚未加该步骤（本地 UI 构建已强制检查）。
4. **`.harness/VERSION`（0.5.4）** 是 harness 模板版本，与产品版本无关，未纳入真源。
