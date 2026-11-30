# Changelog

## 0.2.2 — 2026-12-01

Reconciles the 0.2 line with `main`, which had moved on separately since June. Merges `main` into 0.2 with both histories kept.

### Added from `main`

- `/build-adopt` and `bbp adopt`: survey an existing codebase and recover its spec (from #37).
- Debug SME (`build-debug-sme`), a `debug` workstream in every profile, and enforced escalation: a `failures` count per package, and `dispatch` refuses with exit 7 at two (from #37). In 0.2, tests that fail at `submit` count too, and `transition --failure` counts a failed gate when the package is sent back.
- PMO Lead remit: cost and burn in the scrum recap (a Cost section), and it reports to the user rather than to the Dev Orchestrator (from #37).
- Security SME calibrated to the project's exposure, with scans actually run and a reachability path for every finding (from #37).
- Console-safe terminal output, as `build_platform.termout` (on `main` it was `build_platform.console`, a name 0.2 uses for the web console) (from #37).
- Dashboard shows recent decisions (#53).
- CI hardening: actions pinned to commit SHAs, least-privilege permissions, a locked `requirements.txt`, an explicit ruff ruleset, the Vale `alex` and `write-good` package pins, certifi 2026.10.23 and the pydantic-core pin.

### Kept from 0.2

- The Product Owner and Business Analyst stay separate roles. `main`'s #37 had folded the Product Owner into the Business Analyst. 0.2's governed lifecycle gives each its own phase work.
- Model aliases in agent files, not pinned model ids.

## 0.2.1 — 2026-11-17

Fixes from the first real programme run (13 work packages on the BRAINS programme).

### Fixed

- **Parallel packages no longer collide.** The scope check compares each file with its content at dispatch, and leaves a change inside another started package's files to that package (`other_packages` in the submit result).
- **Resubmit after rework reports the edited files** instead of an empty list.
- **The tier-2 brief lists the same gates as `bbp gate status`.** It used to say code review and QA only.

### Added

- `bbp package --from-file plan.yml [--dry-run]`: all-or-nothing batch creation with dependencies by key.
- `bbp facts add|set|show`: standing facts included in every brief.
- Briefs carry every finding from earlier review rounds, taken from the ledger; nothing is hand-written under `.brains-build/`.
- Rework count in `dispatch` and `gate status`, with a warning at three rounds.
- `--approve-before-start` and `bbp gate approve-start`: a named person's go-ahead before work starts.
- `--sensitive public` for outward-facing work (adds a named person's approval).
- Scope entries can be a folder (`docs/debt/`) or a pattern (`docs/*.md`).
- `bbp edit --append-spec`, `--reason`, `--phase`, `--risk`, `--add-sensitive`.
- `bbp persona list` marks the agents in the project's profile (`--profile-only`).

### Changed

- `bbp init` writes the profile's workstreams; a workstream is added the first time a package uses it.
- `bbp package` checks the deliverable and phase, defaults the phase to the project's current phase, and warns about an executor outside the profile.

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
