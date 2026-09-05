---
title: Welcome to InkNote
source_type: manual
tags:
  - InkNote
  - Getting Started
auto_generated: false
summary: Learn InkNote notes, web capture, AI, projects, settings, sync, and data safety from your first entry onward.
---

# Welcome to InkNote

InkNote is a **local-first, AI-enhanced Markdown notebook and long-form creation workspace**. Your note bodies remain ordinary `.md` files in the current Vault, while InkAgent can help collect, analyze, plan, write, and review within the scope you allow.

> You can create, edit, search, link, import, and export notes without configuring AI. Web research, document understanding, image generation, and professional solvers may require a model, network access, API credentials, or optional components.

Use the five actions below as a quick start, then keep the remaining chapters as an in-Vault manual.

| I want to… | Open… |
| --- | --- |
| Write notes, create folders, or inspect links | **Workspace** |
| Browse all notes and resources | **Gallery** |
| Save a web page as a note | the globe button or **File → Web Capture** |
| Ask AI to research, read attachments, or write | **Agent** |
| Advance a paper, book, or long-running work | **Projects** |
| Inspect versions and sync | **Git** |
| Configure models, search, appearance, and components | the **Settings** gear |

## Start with these five actions

- [ ] Add one sentence below this guide
- [ ] Type `/` and insert a formula, diagram, or columns block
- [ ] Create another note and link it with `[[Note title]]`
- [ ] Press `Cmd/Ctrl + K` and search for what you wrote
- [ ] Open InkAgent and ask: “How should I organize reading notes in InkNote?”

You have now practiced InkNote's essential loop: **capture → connect → retrieve → collaborate with AI**.

## 1. Your Vault

A Vault is an ordinary local folder and an independent notebook repository. You can add multiple Vaults and switch between them from the top of the sidebar.

```text
My Notes/
├── Welcome to InkNote.md
├── Reading/
│   └── Example.md
├── .git/                 # version history
├── .trash/               # recoverable deletions
└── .inknote/             # indexes, assets, projects, and Agent data
```

- Every regular note is a `.md` file; folders appear as sidebar folders.
- Images, annotations, project materials, and internal indexes live in hidden Vault folders.
- InkNote does not require an official cloud. Remote sync uses a Git remote that you configure.
- Do not manually edit databases or indexes inside `.inknote/`. Regular Markdown files remain portable.

## 2. Create and edit notes

The New Note dialog offers three formats:

| Format | Best for |
| --- | --- |
| Single page | everyday notes, knowledge cards, research |
| Multi-page A4 | reports, papers, and paginated printing |
| Handwriting | free-form canvases, sketches, and visual summaries |

Regular notes support headings, lists, tasks, quotes, tables, code, colors, and images. Drag an image or paste a screenshot and InkNote stores it in the Vault with a portable relative Markdown path.

### Insert blocks with `/`

Type `/` on an empty line to open the block menu. Besides common text blocks, InkNote supports Mermaid, D2, math, Chart, maps, Excalidraw, video, columns, writing comments, SQL snapshots, and manual page breaks.

This is an editable Mermaid block; double-click it to inspect the source:

```mermaid
flowchart LR
  A[Capture] --> B[Connect]
  B --> C[Search]
  C --> D[Collaborate with InkAgent]
  D --> A
```

Regular notes can have a pen/highlighter/shape annotation layer. Handwriting notes offer an A4 coordinate canvas with images, sticky notes, arrows, curves, icons, resize, and rotation. The color e-ink display toggle changes only the canvas appearance; it does not modify Markdown.

## 3. Organize and connect knowledge

- Use folders for stable areas and tags for cross-cutting states or topics.
- Gallery provides card, list, and bookshelf views of notes and Vault resources.
- Deleted notes first go to **Settings → Trash** and can be restored during the retention period.
- Type `[[` to link another note, with `[[Note title]]` or `[[Note title|Label]]`.
- The right panel shows outgoing links, backlinks, and nearby notes; the full-screen view shows the entire Vault link graph.

The explicit note-link graph is built from Wiki Links. The AI semantic knowledge graph is separate and derives entities and relationships from content.

## 4. Find information

Press `Cmd/Ctrl + K` for local full-text search across titles, bodies, and tags, with tag and date filters. Ask InkAgent for semantic retrieval when you remember the meaning but not the original words.

Use `@` in the InkAgent composer to reference a specific note:

- “Turn @Meeting notes into an action list.”
- “Compare the risks in @Option A and @Option B.”
- “Review the structure and evidence gaps in @Draft paper.”

Long notes are read in safe chunks or background operations; you do not need to split them manually.

## 5. Collect web pages and read files

### Save a page with Web Capture

Open the globe button, **Workspace → Capture web page**, or **File → Web Capture**. Enter the page URL, choose a destination folder, and select a mode:

| Mode | Needs AI | Best for |
| --- | --- | --- |
| Fast Capture | No | quickly preserving the extracted article as Markdown |
| AI Deep Capture | Yes | cleaning, summarizing, or reorganizing a page with the active LLM |

AI Deep Capture offers **AI Summary**, which produces a structured note, and **Preserve Original**, which keeps the original order and meaning as closely as possible while converting to Markdown.

1. Paste a complete `http://` or `https://` URL.
2. Choose an existing folder, or leave `/ Root` for the Vault top level.
3. Select Fast or AI Deep Capture; choose Summary or Preserve in AI mode.
4. Wait for fetch, extraction, processing, save, and Git steps.
5. Review the title, path, source, and summary, then choose **Open note**.

Captured notes retain the source URL. Fast Capture does not need a model. If AI Deep Capture says the AI engine is unavailable, check **Settings → LLM Service** and test the active Provider. Login-only pages, CAPTCHAs, paywalls, client-side rendering, and anti-bot protection may prevent complete extraction; saving the page as PDF and attaching it to InkAgent is a useful fallback.

> Web Capture is different from Quick Capture. `Cmd/Ctrl + Shift + Space` opens a small window for typing a text note; it does not extract an article URL.

### Search and read attachments in Agent

InkAgent can search and read pages, local PDF, Word, Excel, PowerPoint, text, and images. Attach, drag, paste, or provide a local path.

- “Analyze this URL only; do not create a note.”
- “Analyze this PDF and list conclusions, evidence, and limitations.”
- “Compare these spreadsheets and make a chart.”
- “Import this EPUB as chapter-based Markdown notes.”

Reading or analysis is not saving. Content enters the Vault only when you explicitly request a note, click **Save to note**, or approve the relevant artifact.

## 6. Work with InkAgent

InkAgent supports research, planning, writing, and review around the current Vault or bound project.

### Save and approval boundaries

- When you explicitly request a new note, InkAgent can ask Rust to create the Markdown file, indexes, and Git record.
- Plan steps first produce reviewable Artifacts; you normally click **Save to note** before they become formal notes.
- Long-note edits and project changes use drafts, proposals, or delegated permissions.
- Shell and global file operations remain disabled or require authorization.

### Memory, Skills, and Tool Packs

- Ask InkAgent to remember stable preferences; review or delete them under **Settings → Memory**.
- Skills are on-demand methods such as deep research, data analysis, handwriting notes, and logic reasoning; manage them under **Settings → Skills**.
- Tool Packs provide professional tools for academic search, media, graphs, databases, logic, operations research, and game analysis.

## 7. Projects for long-running work

Use a Project when a result needs a goal, evolving structure, source material, stable context, and multiple tasks. A single everyday note does not need a Project.

### Create a Project

1. Open **Projects** and select **New Project**.
2. Choose a **Novel, Paper, Book, or Blank** template. Templates provide starter structure and context types; all remain editable.
3. Enter a name and goal, then create the Project.
4. Opening it also opens and binds the right-side Agent to that Project. Binding supplies the correct scope; it does not bypass proposals, delegation, or approval.

### The six Project tabs

| Tab | What it does | What belongs there |
| --- | --- | --- |
| Overview | goal, progress, metrics, next tasks, milestones, activity, and pending proposals | the first place to check on each visit |
| Structure | nested deliverables/chapters, create/delete, drag ordering, indent/outdent, status, note binding | the organization of the final result |
| Materials | add Vault notes or import files, filter/preview, tags, citation state, chapter links | PDFs, web sources, interviews, and reference notes |
| Context | people, places, claims, evidence, custom types, covers, sources, and chapter links | facts that must stay consistent across the work |
| Tasks | board/list, status, priority, due date, checklist, links, and Agent plans | concrete next actions |
| Whiteboards | freely place and connect planning items | brainstorming and nonlinear relationship mapping |

The simplest distinction is: **Materials are sources, Context is stable project knowledge, and Structure is the shape of the final deliverable**.

A good sequence is: define goal → import materials → build structure → extract and confirm context → create tasks → collaborate with the bound Agent → review artifacts and proposals.

- Moving Structure nodes changes Project ordering by default; it does not silently reorder note bodies.
- Tasks can link materials, context, structure nodes, notes, checklists, due dates, and an Agent plan.
- **Assign to Agent** binds scope, focuses the task, opens Agent, and prepares an instruction draft. Work starts after you confirm and send it.
- Structure/context changes may enter the proposal queue; accepting artifacts, completing tasks, and applying proposals remain user decisions.

## 8. Settings reference

You do not need to fill every setting. A minimal setup is appearance/language, plus one LLM Provider if you want InkAgent.

### LLM Service

Choose a cloud, regional, gateway, self-hosted, or local Provider. The important fields are:

- **API Key**: stored in the operating system credential store and not shown in plaintext after saving.
- **Model**: the actual model ID exposed by that Provider.
- **Endpoint**: a full versioned URL for OpenAI-compatible services, or the actual local server URL.
- **Save configuration**: saves the profile without switching Agent.
- **Save and enable**: makes it active and restarts/refreshes the AI engine.
- **Test connection**: validates the Key, model, and Endpoint together.

The same tab separately configures **Vision** for image understanding, **Image Generation** Provider/model/size, and **Agent Behavior**. Agent Behavior includes 5–50 maximum tool rounds (default 24) and an end-of-task reflection switch; local tiny/light tiers still have lower hard limits.

### Other Settings tabs

| Tab | What you can configure or manage |
| --- | --- |
| Local AI | install, pause, resume, retry, and verify the AI engine, local runner, models, and browser support available in this release |
| Vault Repositories | add a local path and optional name, switch Vaults, or remove an inactive Vault; removal does not delete note files |
| Git & Sync | Remote URL/branch, HTTPS token/user-password or SSH, auto-commit/push intervals; `0` disables an interval |
| Search Engine | DuckDuckGo, Baidu, Bing, Google, Tavily, or Serper; Google CSE ID, GitHub Token, and image-library keys |
| Local Knowledge Base | register and search Kiwix `.zim` files; source files stay at their original paths |
| Scientific Analysis | enable, install dependencies, and restart for CSV/Excel/JSON statistics and charts |
| Solvers | install and enable Z3, OR-Tools, and OpenSpiel on demand |
| Skills | enable, disable, create, edit, or install Agent methods from GitHub |
| Memory | inspect or delete remembered preferences; saying “remember…” creates one |
| Tools | read-only catalog of always-on, on-demand, authorized, and Project-bound tools |
| Plugins | enable or disable bundled plugins and their editor capabilities |
| Appearance | theme, language, UI font/size, note typography, line numbers, HTML copy theme, diagrams, and pen behavior |
| Trash | restore within seven days, permanently delete, or empty Trash |
| About | version, stack, and documentation |

## 9. Export, history, and safety

InkNote can copy Markdown or themed HTML; export Markdown, HTML, DOCX, and PDF; print notes or folders; and export handwriting as SVG or PNG.

InkNote auto-saves note content and records Git history by operation or interval. Configure remotes, branches, credentials, and push behavior under **Settings → Git & Sync**. Auto-save does not mean every keystroke immediately creates a commit; an interval of `0` disables that timer. Without a Remote you still have local history, but nothing can be pushed. Git is not an InkNote cloud service: you decide whether and where to push.

Whole-note encryption stores the body and annotations as ciphertext. Encrypted content is excluded from semantic indexing. Keep the password safe, and review the note's Git history if an earlier revision may contain plaintext.

## 10. Optional professional capabilities

Some capabilities require extra setup:

- Web and image search may use free providers or configured API keys.
- Image generation needs a supported image provider and credentials.
- Local AI can connect to Ollama, llama.cpp, or LM Studio; bundled model availability depends on the current release.
- Scientific analysis components are installed on demand.
- Z3, OR-Tools, and OpenSpiel are installed and enabled under **Settings → Solvers**.
- LaTeX/TikZ and programmatic video require their respective environments.

## 11. Ask for help

Try asking InkAgent:

- “How do I create backlinks in InkNote?”
- “Why is this encrypted note missing from search?”
- “My model is configured but Agent cannot connect. What should I check?”
- “Why did a plan artifact not appear in my note list?”
- “How do I push this Vault to my own Git remote?”
- “Why did Web Capture save navigation but not the article body?”
- “What is the difference between Project Materials, Context, and Structure?”

For troubleshooting, include your operating system, installed or development build, the UI path you used, the visible error, and the expected result. InkAgent should start with non-destructive checks and ask for state it cannot actually inspect.

---

This guide is an ordinary note. You may edit, move, or delete it; InkNote will not overwrite your version.
