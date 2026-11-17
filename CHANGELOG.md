# Changelog

## 0.2.0 — 2026-11-17

The platform grows from a build loop into a governed lifecycle with support.

### Added

- **Lifecycle phases and stage gates.** Discover, Define, Design, Build, Launch, Operate, each with an exit checklist and a named person's approval (`bbp phase`).
- **Team profiles.** `starter`, `standard`, `saas`, `regulated` choose the active agents and how much people approve.
- **Fourteen new agents** (23 in total): Solution Architect, Governance Lead, Support Lead, Business Analyst, Growth, Privacy and Legal, Data, AI, Documentation, Mechanic, UX and Accessibility, Support Agent, Site Reliability, Maintenance.
- **Tamper-evident ledger** (`ledger.jsonl`) with `bbp govern verify`.
- **Enforced quality gates** derived from tier, risk and sensitivity tags: `bbp gate`, `bbp submit`, `bbp complete`. Separation of duties, scope checking, stale verdicts on rework, attributed overrides.
- **Control assessment and evidence pack** (`bbp govern status`, `bbp govern evidence`, `bbp govern anchor`) mapped to ISO/IEC 27001, ISO/IEC 42001, SOC 2, Essential Eight, the Australian Privacy Principles, NIST AI RMF and NIST SSDF.
- **Support module** (`bbp support`): tickets with response and resolution targets, GitHub Issues import, draft-only replies, incidents with written reviews, a maintenance schedule, reports.
- **Web console** (`bbp console`): one self-contained page for delivery, governance, support and team; a portfolio view across projects.
- **`bbp` command**: one entry point for every command. `bbp status --next` lists work ready to dispatch.
- **`install.sh`** for Linux, macOS and WSL, with backup of the previous install.
- New skills: `build-phase`, `build-govern`, `build-support`, `build-console`.

### Changed

- **Mechanical (tier-1) work no longer needs a local model.** The default engine is the `build-mechanic` subagent. A local model behind an Ollama-compatible endpoint remains available with `--tier1-engine local`.
- Agents use model aliases (`opus`, `sonnet`, `haiku`) instead of pinned model ids.
- Reviewers record their own verdicts; the session no longer marks work done by hand.
- State writes are locked and atomic.
- A new maintenance schedule starts in date, not all overdue.
- Skills use `bbp` and shell-neutral examples.
- `docs/superpowers/` is now `docs/design/`; references to third-party plugins are removed.
- Repository links point to the `BRAINS-Certified` organisation.

### Compatibility

- Projects created with 0.1 load unchanged. They keep the local engine and stay advisory (gates reported, not enforced) until `bbp govern enable --by user:<name>`.
- `bbp transition --to done` on a gate-enforced project now needs the gates passed or `--override` from a person.
- `python -m build_platform.cli.<name>` still works for every command.

## 0.1.0 — 2026-05

First release: nine personas, tier-1 and tier-2 dispatch, scrum, dashboard, portfolio, GitHub mirror.
