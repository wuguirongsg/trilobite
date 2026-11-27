<p align="center">
  <img src="assets/banner.svg" alt="Trilobite——一个活在你电脑上的超级智能体" width="100%">
</p>

<p align="center">
  <b>一个活在你电脑上的超级智能体——自我驱动、主动感知、并且会进化。</b>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green?style=for-the-badge" alt="License: MIT"></a>
  <a href="README.md"><img src="https://img.shields.io/badge/Lang-English-blue?style=for-the-badge" alt="English"></a>
  <a href="#当前状态"><img src="https://img.shields.io/badge/Status-Active%20Development-orange?style=for-the-badge" alt="Status"></a>
  <a href="#快速开始"><img src="https://img.shields.io/badge/Platform-macOS%20%7C%20Windows-lightgrey?style=for-the-badge" alt="Platform"></a>
</p>

Trilobite 不是套了层壳的聊天接口。它是一个本地运行时——Rust 宿主、Python Agent 边车、React 界面——为那些需要几分钟甚至几小时、而不是一轮对话就能完成的任务而建。它能看你的屏幕、和你并排操作真实浏览器、读写文件、执行命令，并在多轮会话之间保持上下文。

## 进化，按生物的方式

大多数自我改进的智能体都在优化某个由人设计出来的奖励函数。Trilobite 没有。

它的进化借自生物学：没有适应度公式，没有奖励模型，没有可以攀爬的梯度。**环境就是裁判**——而环境，就是你和它运行所在的这台机器。

能适应的变化会被保留、遗传给下一代；失败的变化被回退，换一个分支重新尝试。这就是全部算法。没有任何东西在抽象意义上定义「好」：一个代际之所以优秀，是因为使用它的人觉得它优秀。

进化的起点可以在两边。你可以提出要求——*「浏览器再快一点」*、*「邮件这样处理」*——伙伴智能体也可以在自己发现有价值的问题时主动发起一次进化。

但智能体不能改写让它保持安全的那些护栏。凭据、代际指针、回退逻辑和评测基线都在 Rust 宿主里，位于智能体被允许修改的区域之外。进化的探索是开放的，能覆盖的东西不是。

## 它能做什么

| | |
|---|---|
| **自我驱动** | 从真实事件、未完成的工作和证据缺口里形成自己的目标，而不只是等你下一条消息。 |
| **主动感知环境** | 屏幕、摄像头、文件、终端，以及一个它能导航、填表、读取的真实 Chromium 浏览器。 |
| **人机协作浏览器** | 打开一个基于 CEF 的窗口，你可以随时看着它操作、也可以直接接手。它在你旁边干活，不在背后。 |
| **工具包，而不是一长串工具** | 学术检索、用户数据库、生图与视频、Z3 约束求解、OR-Tools 优化、OpenSpiel 博弈分析。按需加载。 |
| **技能** | 兼容 [agentskills.io](https://agentskills.io) 标准的 Markdown 技能。你可以自己写，也可以让智能体为重复任务生成一个。 |
| **会积累的记忆** | 常驻记忆加按天归档的语义检索。决策、踩过的坑、你的偏好，跨会话都不会丢。 |
| **日程** | 用自然语言描述周期任务，转成结构化日程。到点无人值守执行，有明确的错过策略和完整运行记录。 |
| **可回退的自我改进** | 提示词、技能与界面的改动构建成独立代际，由宿主持有的监督器评测后晋升或回退，智能体无法覆盖。 |

## 当前状态

Trilobite 在活跃开发中，能力状态如实标注：

| 能力 | 状态 |
|---|---|
| 多模型对话（OpenAI、Anthropic、Google、DeepSeek、本地 GGUF） | 稳定 |
| 工具包、技能、记忆、计划、深度分析 | 稳定 |
| 项目工作区（需求、任务、资料、白板） | 稳定 |
| 生成式界面（列表、对比、表单） | Beta |
| 语音输入输出（中、英、日、俄） | Beta |
| 日程与无人值守执行 | Beta |
| 人机协作 CEF 浏览器 | Beta |
| 自我进化（代际构建 / 晋升 / 回退） | 实验性 |
| 邮箱（IMAP/SMTP 与信任联系人） | 计划中 |

## 快速开始

需要 Rust、Node.js 20+、pnpm 9+、Python 3.11+ 与 [uv](https://github.com/astral-sh/uv)。

```bash
git clone https://github.com/wuguirongsg/trilobite.git
cd trilobite
pnpm install
cd sidecar && uv sync && cd ..
pnpm dev
```

模型 API Key 在应用设置里填写，存进系统钥匙串，不落在仓库里。

Windows 上请在仓库目录之外构建，避免继承受限会话的完整性标签：

```powershell
.\scripts\dev.ps1
```

## 架构

```mermaid
flowchart TB
  UI["React 界面<br/>对话 · 工作区 · 浏览器视图"] <--> Host["Tauri 宿主（Rust）<br/>窗口 · 存储 · 钥匙串 · git"]
  Host <--> Sidecar["Python 边车<br/>Agent 循环 · 工具 · 记忆"]
  Sidecar --> Packs["工具包<br/>学术 · 数据库 · 求解器 · 媒体"]
  Sidecar --> Skills["技能<br/>agentskills.io"]
  Sidecar --> Memory["记忆<br/>常驻 + 日级归档"]
  Host --> CEF["CEF 浏览器<br/>人机协作"]
  Host --> Gen["代际<br/>baseline · active · previous-good"]
```

Rust 宿主持有智能体不能改写的部分：凭据、代际指针、回退逻辑、评测基线。Python 边车承载 Agent 循环，是设计上允许进化的区域。

## 文档

- [开发说明](DEVELOPMENT.md) — 产品目标、架构决策、仓库策略
- [架构文档](docs/architecture/) — 进化系统、迁移路线
- [设计文档](docs/design/) — 界面与交互决策
- [参与贡献](CONTRIBUTING.md)
- [安全策略](SECURITY.md)

## 参与贡献

欢迎提 issue 和 pull request。动手前请先读 [CONTRIBUTING.md](CONTRIBUTING.md)，里面写了开发流程、我们对改动要求的证据标准，以及如何跑测试。

## 许可证

MIT，见 [LICENSE](LICENSE)。第三方组件见 [NOTICE](NOTICE)。
