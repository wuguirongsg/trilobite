# InkNote

本地优先、AI 增强的个人知识管理工具。数据以 `.md` 纯文本存储，Git 负责版本控制，AI Agent 自动从网页提取内容生成结构化笔记。

## 前置依赖

| 工具 | 版本要求 | 安装 |
|------|----------|------|
| Rust | ≥ 1.80 | `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \| sh` |
| Node.js | ≥ 20 | [nodejs.org](https://nodejs.org) |
| pnpm | ≥ 9 | `npm i -g pnpm` |

macOS 还需要 Xcode Command Line Tools：`xcode-select --install`

## 快速开始

```bash
# 克隆项目
git clone <repo-url> inknote
cd inknote

# 安装前端依赖
pnpm install

# 开发模式（热重载）
pnpm dev

# 生产构建
pnpm build
```

`pnpm dev` 会同时启动 Vite 开发服务器和 Tauri 窗口，代码变更自动刷新。

## 配置 LLM

首次使用需要配置 AI 服务商：

1. 启动应用后点击左下角 **Settings**（齿轮图标）
2. 选择 Provider（OpenAI / Anthropic / Gemini / DeepSeek / 阿里云 / 豆包）
3. 填入对应的 API Key，点击保存
4. API Key 存储在系统 Keychain，不写入任何配置文件

## 使用

- **AI 采集**：在 Agent 面板粘贴网页 URL，点击采集，自动生成笔记存入 `inbox/`
- **编辑笔记**：左侧边栏选择文件，右侧 BlockNote 编辑器打开，保存时自动 Git commit
- **Git 状态**：底部状态栏显示当前分支和待提交数

## 项目结构

```
inknote/
├── crates/
│   ├── inknote-core/        # 数据结构（Note、FrontMatter），无外部内部依赖
│   ├── inknote-storage/     # 本地 .md 文件读写 + Git 操作（git2）
│   ├── inknote-ingestion/   # 网页抓取 + 正文提取（reqwest + readability）
│   └── inknote-agent/       # LLM 调用 + JSON 解析 + Markdown 生成（rig-core）
├── src-tauri/               # Tauri 主进程，IPC 命令层
├── ui/                      # React + TypeScript 前端（Vite）
│   └── src/
│       ├── components/      # 页面组件（Editor、Sidebar、SettingsPage 等）
│       ├── stores/          # 状态管理
│       └── lib/             # Tauri IPC 封装
└── docs/
    └── inknote-prd-architecture.md  # 完整 PRD 和架构设计
```

依赖方向：`inknote-core` ← `storage / ingestion / agent` ← `src-tauri`

## 技术栈

- **后端**：Rust · Tauri 2 · rig-core（LLM）· git2 · keyring
- **前端**：React · TypeScript · Vite · BlockNote · Tailwind CSS
- **计划中**：tantivy（全文搜索）· yt-dlp + Whisper（视频采集）
