<p align="center">
  <img src="assets/banner.svg" alt="Trilobite — a super agent that lives on your machine" width="100%">
</p>

<p align="center">
  <b>A super agent that lives on your machine — it drives itself, perceives its environment, and evolves.</b>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green?style=for-the-badge" alt="License: MIT"></a>
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/Lang-中文-red?style=for-the-badge" alt="中文"></a>
  <a href="#status"><img src="https://img.shields.io/badge/Status-Active%20Development-orange?style=for-the-badge" alt="Status"></a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/Platform-macOS%20%7C%20Windows-lightgrey?style=for-the-badge" alt="Platform"></a>
</p>

Trilobite is not a chat wrapper around an API. It is a local runtime — a Rust host,
a Python agent sidecar, and a React UI — built for work that takes minutes or hours
rather than one turn. It reads your screen, drives a real browser alongside you,
reads and writes files, runs shell commands, and keeps its context across sessions.

## Evolution, the biological way

Most self-improving agents optimize against a reward function someone invented.
Trilobite doesn't have one.

Its evolution borrows from biology instead. There is no fitness formula, no reward
model, no gradient to climb. **The environment is the judge** — and that means you,
plus the machine it runs on.

A change that works survives and is inherited by the next generation. A change that
fails is rolled back, and a different branch is tried. That is the entire algorithm.
Nothing decides what "good" means in the abstract: a generation is good when the
person using it finds it good.

Evolution starts from either side. You can ask for it — *"make the browser faster"*,
*"handle email this way instead"* — or the companion agent can initiate it on its own
when it notices something worth improving.

What the agent cannot do is rewrite the guardrails that make this safe. Credentials,
the generation pointer, rollback logic, and the evaluation baseline live in the Rust
host, outside the region the agent is allowed to modify. Evolution is open-ended in
what it explores, not in what it can override.

## What it does

| | |
|---|---|
| **Self-directed** | Forms its own goals from real events, unfinished work, and evidence gaps — not only from your next message. |
| **Perceives its environment** | Screen, camera, files, terminal, and a real Chromium browser it can navigate, fill, and read. |
| **Human-in-the-loop browser** | Opens a CEF-based window you can watch and take over at any moment. It works next to you, not behind your back. |
| **Tool packs, not one giant tool list** | Academic search, user databases, image/video generation, Z3 constraint solving, OR-Tools optimization, OpenSpiel game analysis. Loaded on demand. |
| **Skills** | Markdown skills compatible with the [agentskills.io](https://agentskills.io) standard. Write your own, or let the agent author one for a recurring task. |
| **Memory that persists** | Resident memory plus a daily archive with semantic search. Decisions, pitfalls, and your preferences survive across conversations. |
| **Schedules** | Periodic work described in natural language, turned into structured schedules. Unattended runs with an explicit misfire policy and full run history. |
| **Versioned self-improvement** | Prompt, skill, and UI changes build into isolated generations, evaluated and promoted or rolled back by a supervisor the agent cannot overwrite. |

## Status

Trilobite is under active development. Capabilities are labeled honestly:

| Capability | Status |
|---|---|
| Multi-model chat (OpenAI, Anthropic, Google, DeepSeek, local GGUF) | Stable |
| Tool packs, skills, memory, plans, deep analysis | Stable |
| Project workspace (requirements, tasks, materials, whiteboards) | Stable |
| Generated UI surfaces (lists, comparisons, forms) | Beta |
| Voice input/output (zh, en, ja, ru) | Beta |
| Schedules and unattended runs | Beta |
| Human-in-the-loop CEF browser | Beta |
| Self-evolution (generation build/promote/rollback) | Experimental |
| Email (IMAP/SMTP with trusted contacts) | Planned |

## Quick start

Requires Rust, Node.js 20+, pnpm 9+, Python 3.11+, and [uv](https://github.com/astral-sh/uv).

```bash
git clone https://github.com/wuguirongsg/trilobite.git
cd trilobite
pnpm install
cd sidecar && uv sync && cd ..
pnpm dev
```

Model API keys are entered in the app settings and stored in the system keychain,
never in the repository.

On Windows, build outside the repository to avoid inherited integrity labels from
restricted agent sessions:

```powershell
.\scripts\dev.ps1
```

## Architecture

```mermaid
flowchart TB
  UI["React UI<br/>chat · workspace · browser view"] <--> Host["Tauri Host (Rust)<br/>windows · storage · keychain · git"]
  Host <--> Sidecar["Python Sidecar<br/>agent loop · tools · memory"]
  Sidecar --> Packs["Tool Packs<br/>academic · database · solvers · media"]
  Sidecar --> Skills["Skills<br/>agentskills.io"]
  Sidecar --> Memory["Memory<br/>resident + daily archive"]
  Host --> CEF["CEF Browser<br/>human-in-the-loop"]
  Host --> Gen["Generations<br/>baseline · active · previous-good"]
```

The Rust host owns everything the agent must not be able to rewrite: credentials,
the generation pointer, rollback, and the evaluation baseline. The Python sidecar
holds the agent loop and is the part designed to evolve.

## Documentation

- [Development guide](DEVELOPMENT.md) — product goals, architecture decisions, repository policy
- [Architecture notes](docs/architecture/) — evolution system, migration roadmap
- [Design docs](docs/design/) — UI and interaction decisions
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first —
it covers the development workflow, the evidence standard we hold changes to, and
how to run the test suites.

## License

MIT. See [LICENSE](LICENSE). Third-party components are listed in [NOTICE](NOTICE).
