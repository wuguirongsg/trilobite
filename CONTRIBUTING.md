# Contributing to Trilobite

Thanks for taking the time to contribute. This document covers how to set up the
project, how we review changes, and the standard we hold changes to.

## Before you start

- For a bug fix or a small UI/text change, open a pull request directly.
- For a new feature, a cross-cutting refactor, or anything that changes a public
  interface, open an issue first so we can agree on scope before you write code.
- For security issues, **do not open a public issue**. See [SECURITY.md](SECURITY.md).

## Development setup

Requirements: Rust (stable), Node.js 20+, pnpm 9+, Python 3.11+, and
[uv](https://github.com/astral-sh/uv).

```bash
pnpm install
cd sidecar && uv sync && cd ..
pnpm dev
```

Useful checks:

```bash
pnpm -C ui build          # type-check and build the frontend
cargo check -p tlb-tauri  # Rust host
cd sidecar && pytest      # Python sidecar
```

On Windows, build outside the repository directory (`.\scripts\dev.ps1`) to avoid
inheriting Low integrity labels from restricted agent sessions.

## Repository layout

| Path | Contents |
|---|---|
| `src-tauri/` | Rust host: windows, storage, keychain, git, CEF helper |
| `crates/` | Shared Rust crates (`trilobite-protocol`, `trilobite-runtime`, `trilobite-capability`) |
| `sidecar/` | Python agent: loop, tools, memory, skills, voice |
| `ui/` | React frontend |
| `skills/` | Bundled skills (agentskills.io format) |
| `experiments/cef-browser/` | CEF browser host used by the human-in-the-loop browser |
| `docs/` | Architecture and design documents |

## The evidence standard

This project has one non-negotiable rule: **a change is not done until there is
checkable evidence that it works.**

- "It compiles" is not evidence that a feature works.
- "The test passes" is evidence only if you ran it and can point at the output.
- If you could not verify something, say so explicitly and describe what remains
  unverified. Partial, honestly-labeled progress is worth more than an optimistic
  claim.

Pull requests that claim completion without evidence will be sent back for
verification.

## Commit messages

One line that says what changed and why. Reference the issue number if there is one.

```
Fix timezone drift in schedule storage (#123)

Schedules were persisted in UTC but read back as local time, so a daily
09:00 task fired at 17:00 in UTC+8. Store the timezone alongside the rule.
```

Keep unrelated changes in separate commits. Do not reformat files you are not
otherwise touching.

## Pull requests

1. Fork and create a branch from `main`.
2. Keep the change scoped to one concern.
3. Add or update tests where behavior changed.
4. Describe what you changed, how you verified it, and what you could not verify.
5. Make sure CI is green before requesting review.

## Code style

- **Rust**: `cargo fmt` and `cargo clippy` clean.
- **Python**: type hints on public functions; keep the sidecar's dependency set lean.
- **TypeScript/React**: `pnpm -C ui build` must pass. Prefer small components over
  large ones with many conditional branches.
- **Comments**: explain *why*, not *what*. A comment that restates the code is noise.

## License

By contributing, you agree that your contributions are licensed under the MIT
License (see [LICENSE](LICENSE)).
