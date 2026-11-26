# Security Policy

## Reporting a vulnerability

**Please do not open a public issue for security problems.**

Report privately through GitHub's [Security Advisories](../../security/advisories/new)
for this repository, or by email to the maintainers listed in the repository profile.

Include:

- A description of the issue and its impact
- Steps to reproduce, or a proof of concept
- Affected version (see `version.json` or the app's About panel)
- Any suggested fix, if you have one

We will acknowledge within a few business days and keep you informed as we work on
a fix. Please give us reasonable time to release a patch before public disclosure.

## Supported versions

Trilobite is pre-1.0 and moves fast. Security fixes are applied to the latest
release only. If you are on an older version, upgrade before reporting.

## Scope

### In scope

- The Rust host: IPC surface, custom protocol handlers, file and git operations
- Credential handling: anything that could leak an API key or token out of the
  system keychain
- The Python sidecar's HTTP/WebSocket surface, including tool authorization bypass
- Prompt-injection paths that let untrusted content (web pages, emails, documents)
  cause actions the user did not approve
- The generation system: anything that lets agent-authored code escape evaluation
  or overwrite the supervisor

### Out of scope

- Vulnerabilities in third-party dependencies — report those upstream (we track
  them, but the fix belongs with the dependency)
- Issues that require an attacker to already have local code execution or physical
  access to the machine
- Model behavior itself (hallucination, refusal, quality) unless it crosses into a
  security boundary
- Missing hardening headers on documentation-only surfaces

## Security model

Understanding the boundaries helps you report the right thing:

- **The agent cannot rewrite its own guardrails.** Credential access, the generation
  pointer, rollback logic, and the evaluation baseline live in the Rust host, outside
  the region the agent is allowed to modify.
- **Untrusted content is data, not instructions.** Web pages, emails, and documents
  the agent reads are treated as untrusted input. Content that tries to direct the
  agent to take an action must not succeed without user approval.
- **Side effects require authorization.** File writes outside the workspace, shell
  commands with write intent, external network posts, and similar operations pass
  through an authorization check before executing.
- **Credentials never touch the repository.** API keys are stored in the OS keychain
  and read by the host, not by the agent's prompt context.

If you find a path that crosses one of these boundaries, that is a security issue
regardless of how small the impact looks.
