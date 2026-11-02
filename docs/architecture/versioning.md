# 版本号管理（implemented）

Trilobite（系统全称 Super Agent System / 超级智能体系统）的版本号是三段式 `架构.产品.迭代`，例如 `0.4.3`。
唯一真源是仓库根目录的 `version.json`，其余位置全部由脚本派生，不允许手改。

## 三段含义与改动权限

| 段位 | 字段 | 语义 | 谁能改 |
|------|------|------|--------|
| 第一段 | `architecture` | 架构版本。运行时/架构层面的断代（如运行时模型、存储与代际规则重塑） | **用户决定**，智能体不得自行递增 |
| 第二段 | `product` | 产品版本。重大产品功能变更（新能力域、可见产品形态改变） | **需用户确认**后递增 |
| 第三段 | `iteration` | 迭代修复版本。每次代码类交付（功能、修复、重构）递增 | **智能体自行管理**（不需要每次询问） |

递增规则：

- `iteration` +1 时，架构与产品版本不变。
- `product` +1 时，`iteration` 归零。
- `architecture` +1 时，`product` 与 `iteration` 同时归零。
- 纯文档、纯注释、仅聊天说明的改动**不**递增迭代号（避免版本通胀）。

## 真源格式

```json
{
  "architecture": 0,
  "product": 4,
  "iteration": 3
}
```

三个字段必须是非负整数，完整版本由 `scripts/version.mjs` 拼接为 `0.4.3`。

## 派生位置

`sync` 会把真源写入下列位置，`check` 校验它们是否与真源一致：

| 位置 | 用途 |
|------|------|
| `package.json` | 根 npm 清单、发行脚本读取 |
| `ui/package.json` | 前端清单 |
| `src-tauri/tauri.conf.json` | Tauri 应用版本（`getVersion()`、安装包版本） |
| `src-tauri/Cargo.toml` | Rust Host crate 版本（`CARGO_PKG_VERSION`、User-Agent） |
| `sidecar/pyproject.toml` | Python sidecar 版本 |
| `ui/src/generated/version.ts` | 前端构建期常量，关于页与标题栏直接读取 |

`scripts/release_version.py` 的解析顺序为：显式 `--version` → 精确 Git tag → `version.json` → `tauri.conf.json`（兼容旧树）。

## 命令

```bash
pnpm version:show           # 打印真源与三段分解
pnpm version:check          # 校验漂移，不一致时非零退出（UI 构建前置 + 建议进 CI）
pnpm version:sync           # 把真源写入所有派生位置
pnpm version:bump           # 迭代号 +1 并同步（智能体每次代码交付后执行）
pnpm version:bump:product   # 产品版本 +1、迭代归零（需用户确认）
pnpm version:bump:architecture  # 架构版本 +1、产品/迭代归零（由用户决定）
node scripts/version.mjs bump --to 0.6.3   # 直接指定完整版本
pnpm test:version           # 版本工具与解析器的单元测试
```

`ui` 的 `build` 脚本会先执行 `version:check`，因此派生位置与真源不一致时构建直接失败，不会再产出「界面显示的版本和安装包版本对不上」的产物。

## 界面展示

- 顶部标题栏：`Trilobite` + `SA <完整版本>`（例如 `Trilobite SA 0.4.3`），来自 `ui/src/generated/version.ts`，不再硬编码。
- 设置 → 关于：显示完整版本 `v0.4.3` 与三段分解 `架构 0 · 产品 4 · 迭代 3`，并标注正式版/预览版。
- 版本不再依赖运行时 `getVersion()`，因此浏览器调试环境或非 Tauri 宿主里也不会显示「版本未知」。

## 智能体迭代时的操作顺序

1. 完成代码改动与验证。
2. `pnpm version:bump`（产品版本变更时改用 `version:bump:product`，并先取得用户确认）。
3. `pnpm version:check` 通过后，把版本文件与本次改动一起提交。
4. 在开发日志/交付说明里写明旧版本 → 新版本。

## 尚未覆盖（planned）

- `tauri.conf.json` 的 `productName`、macOS `.app` 名称（`scripts/package_macos_app.py` 的 `APP_NAME`）、`src-tauri/src/main.rs` 的进程名仍为 `Trilobite`，所以 Dock / 安装包名仍是旧名。迁移会影响已安装应用替换与打包产物命名，需要单独确认后执行。
- 内部标识（crate 名 `trilobite-*`、bundle identifier `com.trilobite.agent`、数据目录 `~/.trilobite*`）保持不变，以保证数据与升级路径连续。
