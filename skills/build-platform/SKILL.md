---
name: build-platform
description: Master entry point for the BRAINS Build Platform. Use when the user starts or continues a governed build or support project — an idea to assess, deliverables to define, work packages to dispatch, a scrum, a phase change, an audit or evidence request, a support ticket, an incident, or "where does this stand". Routes to the build-* skills.
---

# BRAINS Build Platform

A project moves through six phases — **Discover, Define, Design, Build, Launch, Operate** — run by a team of specialist agents. Every action is written to files under `.brains-build/` and to a tamper-evident ledger, and work cannot close until its quality gates have recorded verdicts.

All commands run through one CLI: `bbp <command>` (`bbp --help` lists them; add `--json` for structured output). If `bbp` is not on the path, use `python3 -m build_platform.cli.main <command>`.

## Pick the skill

| The user wants to | Skill |
|---|---|
| Start a project; choose team size and strictness | `build-init` |
| Bring an existing codebase under the platform: survey it and recover the spec | `build-adopt` |
| Know what the current phase needs, or move to the next phase | `build-phase` |
| Break a deliverable into work packages | `build-package` |
| Run a work package through execution, review and close | `build-dispatch` |
| Burn down pre-authorised mechanical work unattended | `build-loop` |
| Weekly scrum; schedule the reminder | `build-scrum`, `build-schedule-scrum` |
| Status of the project or one work package | `build-status` |
| Log a decision | `build-decision` |
| See the dashboard or the web console | `build-dashboard`, `build-console` |
| Check integrity, controls, overrides; export an evidence pack | `build-govern` |
| Tickets, incidents, maintenance, support reports | `build-support` |
| History of a work package | `build-timeline` |
| Add a custom persona; cross-project view; GitHub mirror | `build-persona`, `build-portfolio`, `build-mirror` |

## The team

Sized by the project's **profile** (`starter`, `standard`, `saas`, `regulated`). `bbp phase status --json` shows the profile; `bbp init` output lists its active personas. Assign work only to personas in the profile.

- **Lead:** PMO Lead, Product Owner, Dev Orchestrator, Solution Architect, Governance Lead, Support Lead
- **Business:** Business Analyst, Growth, Privacy and Legal
- **Build:** Backend, Frontend, Data, DevOps, AI, Documentation, Mechanic (tier-1)
- **Review:** Code Review, QA, Security, UX and Accessibility
- **Diagnose:** Debug (takes a work package after two failed attempts, or any package whose cause is unknown)
- **Operate:** Support Agent, Site Reliability, Maintenance

Agent ids are `build-<name>` (for example `build-qa-sme`); spawn them with the Agent tool, one work package or one task per spawn.

## How work is governed

- **Tier 1** is mechanical work (small, fully specified). It goes to the engine named in `config.yml`: the `build-mechanic` subagent by default, or a local model. **Tier 2** is judgement work and goes to a specialist.
- **Gates** are derived from the work package: review and QA always; security, privacy, accessibility, AI and architecture reviews when the package is tagged; a named person's approval when risk is high. `bbp gate status --wp WP-X` shows them.
- **Separation of duties:** whoever did the work cannot give a verdict on it. The CLI refuses.
- **Overrides** are allowed only for a person (`--by user:<name>`) with a reason, and they are recorded and shown on every dashboard.
- **Autonomy:** `manual` (default) pauses at each step; `review-on-complete` runs execution and reviews, then waits; `auto` is tier-1, low-risk, untagged work only.

## Rules for this session

1. Files are the record. Read state through the CLI before reasoning about it; never rely on conversation memory for status.
2. Never edit anything under `.brains-build/` by hand. Only CLI commands change state, because only they write the ledger.
3. You are the conductor, not a reviewer: do not record gate verdicts yourself. Reviewers record their own.
4. Never pass `--override`, record `human-approval`, or advance a phase on your own judgement. Those need the user's explicit say-so in this conversation, recorded as `user:<their name>`.
5. Read only what the current step needs; pass each agent its brief path, not pasted context.
6. Refresh the views after state changes: `bbp dashboard`, and `bbp console` when the user is watching it.
