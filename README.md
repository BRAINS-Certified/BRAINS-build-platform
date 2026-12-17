<!-- markdownlint-disable MD041 (brand banner starts with a centered HTML block) -->
<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/BRAINS-Certified/.github/main/profile/brand-mark-dark-bg.png">
  <img alt="BRAINS" src="https://raw.githubusercontent.com/BRAINS-Certified/.github/main/profile/brand-mark-light-bg.png" width="220">
</picture>

# BRAINS Build Platform

<!-- markdownlint-disable-next-line MD001 (intentional tagline subtitle) -->
### Governed, agent-run delivery and support: from idea to supported product

<br />

[![BRAINS Standard Certified](https://img.shields.io/badge/BRAINS-Standard%20Certified-D99518?style=for-the-badge&labelColor=0A0A0A)](https://github.com/BRAINS-Certified/BRAINS-template-repo)
[![Status](https://img.shields.io/badge/status-v0.2.2-D99518?style=for-the-badge&labelColor=0A0A0A)](https://github.com/BRAINS-Certified/BRAINS-build-platform/releases)
[![Tests](https://img.shields.io/badge/tests-passing-2A8B91?style=for-the-badge&labelColor=0A0A0A)](#run-the-tests)
[![Python](https://img.shields.io/badge/python-3.11%2B-D99518?style=for-the-badge&logo=python&logoColor=FFFFFF&labelColor=0A0A0A)](#install)
[![Licence](https://img.shields.io/badge/licence-Apache%202.0-0A0A0A?style=for-the-badge&labelColor=D99518)](LICENSE)
[![Discord](https://img.shields.io/badge/Discord-Community-5865F2?style=for-the-badge&logo=discord&logoColor=FFFFFF&labelColor=0A0A0A)](https://discord.gg/BEmTXXscBr)
[![Bluesky](https://img.shields.io/badge/Bluesky-%40brainscertified.com-D99518?style=for-the-badge&logo=bluesky&logoColor=FFFFFF&labelColor=0A0A0A)](https://bsky.app/profile/brainscertified.com)
[![Incubator](https://img.shields.io/badge/BRAINS-Incubator-4DA8FF?style=for-the-badge&labelColor=0A0A0A)](https://github.com/BRAINS-Certified)

<br />

<a href="https://github.com/BRAINS-Certified/BRAINS-template-repo" title="Meets the BRAINS standard floor — click for the standard"><img src=".github/badges/brains-standard-certified.svg" alt="BRAINS Certified — Repository Standard" height="86"></a>

<br />

[Install ↓](#install) · [Lifecycle ↓](#the-lifecycle) · [The team ↓](#the-team) · [Governance ↓](#how-work-is-governed) · [Support ↓](#support-after-launch) · [Quickstart ↓](#quickstart)

</div>

---

## What this is

The Build Platform runs a software product from first idea to supported service with a team of AI specialists, and keeps proof of everything they did.

- **A full lifecycle.** Six phases: Discover, Define, Design, Build, Launch, Operate. Each phase has an exit checklist, and a named person approves the move to the next one.
- **A team sized to the job.** Twenty-three specialist agents. A profile picks which ones are active, from a small-business concept to a regulated service.
- **Gates that are enforced.** Work cannot close until review, testing and any security, privacy, accessibility or AI checks have recorded verdicts. Whoever did the work cannot approve it.
- **A tamper-evident record.** Every action goes into a hash-chained ledger. One command checks nothing was changed afterwards. Another exports an evidence pack for an auditor.
- **Support after launch.** Tickets with response targets, incidents with written reviews, scheduled maintenance, and a support report.

State lives in a `.brains-build/` folder inside your project. Nothing is held in an agent's memory.

> **State on disk, not in heads.** Every status, decision, verdict and override is a file. The PMO Lead rebuilds the picture from evidence, not memory.

---

## Architecture

```mermaid
flowchart TD
    U["<b>You</b><br/><span style='font-size:11px'>approve phases · approve high-risk work · decide overrides</span>"]:::user

    subgraph SKILLS["Skills (~/.claude/skills/)"]
      direction LR
      MS["<b>build-platform</b><br/>router"]:::skill
      VS["<b>17 verb skills</b><br/>init · phase · package · dispatch · loop · scrum<br/>status · decision · dashboard · console · govern · support · ..."]:::skill
    end

    subgraph AGENTS["Agents (~/.claude/agents/build/)"]
      direction LR
      LEAD["<b>Lead</b><br/>PMO · Product · Orchestrator<br/>Architect · Governance · Support"]:::lead
      SME["<b>Specialists</b><br/>business · build · review · operate"]:::sme
    end

    subgraph PKG["build_platform (the bbp command)"]
      direction LR
      STATE["<b>State</b><br/>schemas · locks"]:::pkg
      GATES["<b>Gates</b><br/>policy · verdicts"]:::pkg
      LEDGER["<b>Ledger</b><br/>hash chain · evidence"]:::pkg
      SUP["<b>Support</b><br/>tickets · incidents"]:::pkg
    end

    FS[".brains-build/<br/><span style='font-size:11px'>project · work packages · ledger · audit<br/>support · evidence · dashboards</span>"]:::state

    U --> SKILLS
    SKILLS --> AGENTS
    SKILLS --> PKG
    AGENTS --> PKG
    PKG --> FS

    classDef user fill:#0A0A0A,stroke:#D99518,stroke-width:2px,color:#FFFFFF
    classDef skill fill:#D99518,stroke:#0A0A0A,stroke-width:2px,color:#0A0A0A
    classDef lead fill:#FFFFFF,stroke:#D99518,stroke-width:2px,color:#0A0A0A
    classDef sme fill:#FFFFFF,stroke:#4DA8FF,stroke-width:2px,color:#0A0A0A
    classDef pkg fill:#F5F5F5,stroke:#0A0A0A,stroke-width:1px,color:#0A0A0A
    classDef state fill:#2A8B91,stroke:#0A0A0A,stroke-width:2px,color:#FFFFFF
```

Three layers, one rule each:

- **Skills** route the work. They tell the session what to do next, not how to do it.
- **Agents** do and judge. Each has a fixed role, a tool allowlist and an output contract.
- **Python** keeps the record. Only the `bbp` command changes state, because only it writes the ledger.

---

## The lifecycle

| Phase | Led by | It ends when |
|---|---|---|
| **Discover** | Product Owner | The problem, customer, business model and risks are written down, and a person decides to proceed |
| **Define** | Product Owner | Deliverables have testable acceptance criteria; scope, data and obligations are identified |
| **Design** | Solution Architect | Architecture, threat model, privacy approach, user journeys and operability are decided |
| **Build** | Dev Orchestrator | Deliverables are done through their gates; tests and the security review pass; docs exist |
| **Launch** | DevOps | Release is repeatable with a rollback; restore is tested; monitoring and support are live; a person approves go-live |
| **Operate** | Support Lead | Ongoing |

`bbp phase status` shows the checklist. `bbp phase advance --by user:<name>` records the approval. An item can be waived, but only with a reason, and the waiver is kept.

---

## The team

Agents are Claude subagents installed to `~/.claude/agents/build/`. A **profile** chooses who is active.

| Area | Agents |
|---|---|
| **Lead** | PMO Lead · Product Owner · Dev Orchestrator · Solution Architect · Governance Lead · Support Lead |
| **Business** | Business Analyst · Growth · Privacy and Legal |
| **Build** | Backend · Frontend · Data · DevOps · AI · Documentation · Mechanic |
| **Review** | Code Review · QA · Security · UX and Accessibility |
| **Diagnose** | Debug (takes a work package after two failed attempts) |
| **Operate** | Support Agent · Site Reliability · Maintenance |

| Profile | For | Active agents | People approve |
|---|---|---|---|
| `starter` | A small-business concept, internal tool or prototype | 13 | High-risk work |
| `standard` | A product with real customers and data | 19 | High-risk work |
| `saas` | A multi-tenant paid service | 24 | High-risk work |
| `regulated` | Health, finance, government or certified work | 24 | Medium and high-risk work |

Add your own with `/build-persona`.

---

## How work is governed

### Work packages and tiers

A deliverable is split into work packages. Each names its files, its acceptance criteria, its risk and any sensitivity tags.

- **Tier 1** is mechanical work: at most three files, one transformation, no design decision. It goes to a small, fast agent (the Mechanic), or to a local model if you prefer.
- **Tier 2** is judgement work. It goes to the specialist for that area.

### Gates

The platform works out which gates a work package needs. You do not pick them by hand.

| Gate | Needed when | Given by |
|---|---|---|
| Orchestrator review | Tier 1 | Dev Orchestrator |
| Code review | Tier 2 | Code Review |
| Acceptance tests | Always | QA |
| Security | Tagged `auth`, `data`, `secrets`, `deps`, `infra`, `payments`, `pii` | Security |
| Privacy | Tagged `pii`, `payments` | Privacy and Legal |
| Accessibility | Tagged `ui` | UX and Accessibility |
| AI review | Tagged `ai` | AI |
| Architecture | Tagged `architecture` | Solution Architect |
| Human approval | Risk is high (or medium, in `regulated`) | A named person |

`bbp complete` refuses to close a work package while a gate is missing or failed. Three more rules are enforced by the command, not by convention:

1. **Separation of duties.** The agent that did the work cannot give a verdict on it.
2. **Scope.** `bbp submit` refuses changes to files the work package did not name.
3. **Rework resets reviews.** If work is sent back, earlier verdicts no longer count.

A person can override a gate. It needs their name and a reason, it is recorded, and it shows on every dashboard.

### Autonomy

Every work package carries an `autonomy` setting. The default is the safest.

| Mode | What happens |
|---|---|
| `manual` *(default)* | The session asks before dispatching, submitting and closing |
| `review-on-complete` | Execution and reviews run; you approve before it closes |
| `auto` | `/build-loop` runs it unattended and stops at the first failure. Tier 1, low risk, no sensitivity tags only |

Out of the box the platform never pushes to a remote, opens a pull request, sends a message to a customer, or deploys. Those stay with you.

### The ledger and the evidence pack

Every state change, verdict, approval, override and decision is one line in `.brains-build/ledger.jsonl`. Each line holds the hash of the line before it. Audit files and incident reviews are hashed into it too.

```bash
bbp govern verify     # was anything changed after the fact?
bbp govern status     # 14 controls: met, partial, not met
bbp govern evidence   # export a pack an auditor can read without the platform
bbp govern anchor     # commit the ledger so its head hash is also held in git
```

The evidence pack maps the platform's controls to clauses in ISO/IEC 27001, ISO/IEC 42001, SOC 2, the ASD Essential Eight, the Australian Privacy Principles, the NIST AI Risk Management Framework and NIST SSDF.

> **What this is not.** The mapping is our own guide to where evidence lives. It is not a certification, and no assessor has reviewed it. The ledger proves a record was not altered later; commit or anchor it so the whole file cannot be swapped without trace.

---

## Support after launch

Switch it on at launch with `bbp support init`.

| Part | What it does |
|---|---|
| **Tickets** | Log, triage by impact (sev1 to sev4), assign, and track against response and resolution targets. Import from GitHub Issues |
| **Replies** | The Support Agent drafts them. Nothing is sent by an agent; a person approves and sends |
| **Incidents** | A timeline as it happens, mitigation, resolution, and a blameless written review. Each action becomes a work package |
| **Maintenance** | A schedule for patching, backup-restore tests, certificates, access reviews and cost reviews. Each completion needs evidence |
| **Reports** | Volumes, targets met, breaches, incidents and time to resolve, maintenance done and overdue |

A fix raised from a ticket goes through the same gates as any other change.

---

## The console

```bash
bbp console              # one project
bbp console --portfolio  # every registered project
```

One self-contained web page: the lifecycle track, what needs attention, work packages with their gates, controls and overrides, the support queue and the team. It makes no network requests, so you can open it locally or host it anywhere.

---

## Install

Linux, macOS or WSL:

```bash
git clone https://github.com/BRAINS-Certified/BRAINS-build-platform.git
cd BRAINS-build-platform
python3 -m pip install -e ".[dev]"   # or use a virtual environment
./install.sh
```

Windows (PowerShell): the same steps, with `.\install.ps1`.

The installer copies 18 skills to `~/.claude/skills/` and 23 agents to `~/.claude/agents/build/`, and adds the `bbp` command. It moves any earlier install to `~/.claude/backups/` first.

**The installer runs pip.** Before it copies anything it checks each dependency in `pyproject.toml` against the version installed in the Python it will use. It prints which Python that is, and what is missing or older than the minimum (an old copy of `filelock` is the usual case). It then runs `python -m pip install --upgrade -c requirements.txt <those packages>` in that Python, so the versions reviewed in `requirements.txt` are the ones you get. Use a virtual environment, or set `PYTHON=/path/to/python`, if you do not want your system Python changed.

Set `BBP_NO_PIP=1` to stop pip from running. The installer then prints the command, installs nothing and exits with an error if anything is missing or too old. It also stops, installing nothing, if a dependency line in `pyproject.toml` is not a plain `name>=version`. `install.sh` works with bash 3.2 (the macOS default). `install.ps1` does the same checks and honours the same variables, and a CI job tests it on Windows.

**Local model (optional).** Mechanical work can run on a local model instead of the Mechanic agent. Start a project with `bbp init --tier1-engine local` and point the `ollama` block in `.brains-build/config.yml` at any Ollama-compatible server.

---

## Quickstart

In Claude Code, in your project folder:

| Step | Say | What happens |
|---|---|---|
| 1 | `/build-init` | Pick a profile and a starting phase; define the deliverables. For code that already exists, `/build-adopt` surveys it and recovers the spec first |
| 2 | `/build-phase` | See what the phase needs; the phase lead and specialists do the work |
| 3 | `/build-package` | The Dev Orchestrator splits a deliverable into work packages, with tier, risk and tags |
| 4 | `/build-dispatch` | Execute, submit, review, close: each step recorded |
| 5 | `/build-scrum` | The PMO Lead writes the weekly recap and surfaces blockers |
| 6 | `/build-govern` | Check integrity and controls; export evidence |
| 7 | `/build-support` | After launch: tickets, incidents, maintenance, reports |

`/build-status`, `/build-dashboard` and `/build-console` show where things stand at any time.

---

## What's in the repo

```text
BRAINS-build-platform/
├── src/build_platform/
│   ├── schemas.py · state.py        # models; locked, atomic reads and writes
│   ├── ledger.py                    # hash-chained record and verification
│   ├── gates.py · lifecycle.py      # gate policy; phases, profiles, stage gates
│   ├── controls.py · evidence.py    # control assessment; evidence pack
│   ├── support.py                   # tickets, incidents, maintenance, reports
│   ├── dispatcher.py                # briefs for agents; optional local-model path
│   ├── console.py · render_dashboard.py
│   ├── survey.py                    # /build-adopt: survey an existing codebase
│   ├── termout.py                   # console-safe terminal output
│   ├── data/                        # controls.yml, profiles.yml
│   ├── cli/                         # the bbp command
│   └── templates/
├── skills/build-*/SKILL.md          # 19 skills
├── agents/build-*.md                # 24 agents
├── tests/                           # pytest suite
├── docs/                            # CLI reference, governance, review, design history
├── install.sh · install.ps1
└── pyproject.toml
```

Per-project state lives in `.brains-build/` inside the project you are building, not in this repo.

---

## Run the tests

```bash
python3 -m pytest
```

The suite covers the ledger (edited, deleted and reordered records are detected), gate enforcement, separation of duties, overrides, stage gates, the evidence pack, the support module and the console, plus an end-to-end run.

---

## Where this fits in BRAINS

This is a **BRAINS Incubator** project. It is internal tooling, reusable across any project the Incubator runs. We use it to drive other Incubator builds. It is also open to community contributors who want the same delivery model for their own work.

| | |
|---|---|
| ![Incubator](https://img.shields.io/badge/BRAINS-Incubator-4DA8FF?style=flat-square&labelColor=0A0A0A) | New projects, partnerships, prototypes — see the [BRAINS org page](https://github.com/BRAINS-Certified) |
| ![Resume](https://img.shields.io/badge/-brains--resume-D99518?style=flat-square&labelColor=0A0A0A) | The first live Incubator project — [ND-aware résumé toolkit](https://github.com/BRAINS-Certified/BRAINS-resume-skill) |
| ![Discord](https://img.shields.io/badge/-Discord-5865F2?style=flat-square&logo=discord&logoColor=FFFFFF&labelColor=0A0A0A) | Join the BRAINS Community — [discord.gg/BEmTXXscBr](https://discord.gg/BEmTXXscBr) |

| ![Bluesky](https://img.shields.io/badge/-Bluesky-D99518?style=flat-square&logo=bluesky&logoColor=FFFFFF&labelColor=0A0A0A) | Follow updates — [@brainscertified.com on Bluesky](https://bsky.app/profile/brainscertified.com) |
Want to use the platform on your own project, or contribute? See the Incubator application process on the [org page](https://github.com/BRAINS-Certified#apply-to-join-the-incubator). Or jump into [the Discord](https://discord.gg/BEmTXXscBr) to talk first. Or follow updates on [Bluesky](https://bsky.app/profile/brainscertified.com).

---

## Design & plan

The design and implementation are public.

- [CLI reference](docs/cli-reference.md) — every verb, every option, every output shape
- [Governance](docs/governance.md) — the ledger, gates, controls and what the evidence pack contains
- [Flagship review (2026-11-17)](docs/review/2026-11-17-flagship-review.md) — what v0.2 changed and why, and what is still open
- [Changelog](CHANGELOG.md)
- Design history: [v0.1 spec](docs/design/specs/2026-05-25-brains-build-platform-design.md) · [v0.1 plan](docs/design/plans/2026-05-25-brains-build-platform.md)

---

## Licence

Apache License 2.0 — see [LICENSE](LICENSE).

You may use, change, and share this software in commercial and non-commercial settings, under the licence terms. The Apache 2.0 licence also gives an explicit patent grant from contributors.

---

<div align="center">

<br />

**Built by neurodivergent minds, for neurodivergent people.**

<br />

[![Made by](https://img.shields.io/badge/built%20by-neurodivergent%20minds-0A0A0A?style=for-the-badge&labelColor=D99518)](https://brainscertified.com)

</div>
