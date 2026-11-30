# Flagship review — 17 November 2026

A full review of the BRAINS Build Platform (v0.1.0), and what v0.2.0 changes as a result. Requested by Matthew; decisions he made during the review are marked **Decided**.

## Verdict on v0.1

A sound build loop with good bones (state on disk, a thin skill layer, a tested Python core) that stopped at "code is written". It could not show who approved anything, it covered one phase of a product's life, it needed a local model server to work at all, and it only installed cleanly on Windows. None of that is fatal; all of it had to change before the platform could carry BRAINS' or Shard's name in front of a customer or an auditor.

## What the review found

### Governance and auditability

| Finding | Why it matters | v0.2 |
|---|---|---|
| Gates were instructions in a skill file, not enforced. Any work package could be moved to `done` with one command and no review on record. | "We always review" was a claim, not a fact. | `complete` refuses until every required gate has a recorded passing verdict. |
| Audit entries were plain files, editable after the fact, with no way to detect a change. | An audit trail that can be quietly rewritten proves nothing. | Hash-chained ledger; `govern verify` detects edits, deletions, reordering and changed audit files. |
| No record of who approved work, and nothing stopping an agent approving its own work. | Separation of duties is the first thing an assessor asks about. | Verdicts carry an actor; the author's verdict is refused; human approval must be `user:<name>`. |
| Tier-2 work had no audit entry at completion; the session was told to "update state" by hand. | The riskiest work had the thinnest record. | `submit` and `complete` write the audit entry and ledger records for every tier. |
| No scope enforcement: an executor could change any file. | Changes nobody asked for or reviewed. | `submit` refuses files outside the work package. |
| Security review was triggered by the session noticing a work package "looked sensitive". | A missed judgement removed the check silently. | Risk and sensitivity tags on the work package derive the gates. |
| Work-package state was rewritten in place with no lock. | Two sessions could lose each other's updates. | All writes locked and atomic. |
| Nothing mapped to any standard. | No route to "show me your evidence for A.8.32". | Fourteen controls, measured, mapped to seven frameworks; evidence pack export. |

### Scope and team

| Finding | v0.2 |
|---|---|
| Build phase only. Nothing before it (is this worth building, what data will it hold, how is it designed) and nothing after it (launch, support). | Six phases with stage gates. |
| Nine agents, all engineering. No business, privacy, architecture, data, AI, accessibility, documentation or operations roles. | Twenty-three agents in five areas. |
| One team for every project, whatever its size or risk. | Four profiles: `starter`, `standard`, `saas`, `regulated`. |
| No support capability at all. | Support module: tickets, targets, incidents, maintenance, reports; four operations agents. |
| Only a markdown dashboard and a basic HTML one; nothing for governance or support. | Web console covering delivery, governance, support and team, plus a portfolio view. |

### Efficiency and robustness

| Finding | v0.2 |
|---|---|
| Tier-1 work required a local Ollama server and two pulled models; without them, dispatch failed. | **Decided: pluggable.** Default is a small Claude subagent (`build-mechanic`); local model is opt-in. |
| The local-model path asked a 7B model to emit a unified diff, then validated and retried it. The v0.1 dogfood report records malformed diffs, changes outside the requested scope and output that was structurally valid but wrong. | The subagent edits files directly; no diff parsing in the default path. |
| Agents pinned to model ids that are now two generations old (`claude-opus-4-7`, `claude-sonnet-4-6`). | Aliases (`opus`, `sonnet`, `haiku`) that track the current models. |
| "Dispatch next" told the session to work out the next package from a status call that only returned counts. | `bbp status --next`. |
| Eighteen separate `python -m build_platform.cli.x` entry points, PowerShell-only examples, a Windows-only installer. This estate runs on Linux. | One `bbp` command; shell-neutral skills; `install.sh` with backup. |
| A fresh support schedule would have shown every task overdue on day one. | Tasks fall due one cadence after the schedule starts. |

### References to other products

| Reference | Action |
|---|---|
| `docs/superpowers/` folder; two "may invoke superpowers:…" lines in the spec; a "REQUIRED SUB-SKILL: superpowers:…" line and an execution-handoff section in the plan | Folder renamed `docs/design/`; lines removed; both documents marked historical. No skill or agent ever depended on it. |
| Ollama, qwen2.5-coder, llama3.2 named throughout as required | **Kept, as optional.** It is the honest name of the protocol the local engine speaks. No longer required, no longer in install steps. |
| `shard-BRAINS` GitHub organisation in links and badges | Updated to `BRAINS-Certified`. |
| GitHub (mirror, issue import) | Kept: optional integrations, off by default. |

## Decisions made in the review

- **Positioning: internal first.** Prove it on estate and client work before publishing. The repository is already public and Apache-2.0, so "internal first" here means no announcement, no plugin-marketplace listing and no version tag until it has a track record.
- **Mechanical work: pluggable**, Claude subagent by default.
- **Support v1: all four parts** (tickets and triage, incidents, maintenance, customer help), plus a consolidated view and reporting.
- **Standards: ISO 27001, ISO 42001, SOC 2, Essential Eight and Australian Privacy.**

### On the NIST AI RMF question

Matthew asked whether there is value in adding the AI RMF now, given it will become a standard on the audit platform.

**Yes, and it is done, because it cost almost nothing here.** The evidence is the same evidence; the RMF is one more column in the mapping. Two things made it worth doing now rather than later:

1. The AI RMF is the framework most likely to be named by US customers and by anyone asking specifically about *AI* governance, which is exactly what this platform is. ISO 42001 certifies a management system; the RMF is what people cite when they ask "how do you manage AI risk". Having both mapped is a stronger story than either.
2. The inbox folder also holds **NIST SP 800-218 (SSDF)**, the Secure Software Development Framework. For a tool whose job is building software, SSDF is the most directly relevant document in that folder, so it is mapped too.

What is *not* done: the mapping uses the RMF's core subcategories (GOVERN, MAP, MEASURE, MANAGE). The Playbook's suggested actions and the Generative AI Profile (NIST AI 600-1) are not mapped. That is the right depth until Shard Audit takes the RMF on as a standard, at which point the mapping here should be reconciled with the audit platform's control library so the two agree.

## What makes it a flagship, and what still stands in the way

**The claim worth making:** *an AI team that can prove its work.* Most agent frameworks demonstrate that agents can write code. This one answers the question a buyer, a board or an assessor actually asks: who checked it, who approved it, and can you show me. That is where BRAINS (standards, neuroinclusion, accessibility as a first-class gate) and Shard (audit, governance) already have standing, and it is a claim competitors cannot make by adding a feature.

To earn it, in order:

1. **Run it for real.** v0.2 is tested by 357 automated tests, an end-to-end run through the real commands, and one small trial with real agents (a mechanical work package executed by the Mechanic, reviewed by the Dev Orchestrator and QA, then closed; the trial exposed and fixed one flaw in the scope check). It has **not** yet run a whole project. The first job is one real build through all six phases. Suggested: the next Shard client build or a BRAINS internal tool, on the `saas` profile.
2. **Have the control mapping reviewed** by someone qualified (Shard Audit is the obvious reviewer). Until then every clause reference carries a "not a certification" notice, and it should.
3. **Authenticate approvers.** Today a human approval is whoever typed `user:matthew`. That is fine for a sole operator and not fine for a team. Options: sign approvals with an SSH or GPG key, or take the actor from CI identity.
4. **Anchor the ledger outside the machine.** `govern anchor` uses git. A stronger version writes the head hash to a timestamping service or the audit platform.
5. **Publish as a plugin** when ready. The repository layout already matches a Claude Code plugin; the remaining work is a manifest and renaming agent references to the namespaced form. Deferred under "internal first".
6. **Dogfood reports as evidence.** Publish the evidence pack from a real build, redacted. Nothing sells this better than the pack itself.

## Not done in v0.2

- Email and web-form ticket intake (manual entry and GitHub Issues only).
- A live, auto-refreshing console; the page is a snapshot regenerated on demand or with the dashboard. A Claude Code sidebar panel like the estate, Kenji and ShardEval ones would fit here.
- Token and cost capture for subagent work (the platform cannot see a subagent's usage; local-model usage is captured).
- Scheduled support runs (a routine that works the queue daily). The existing scrum reminder mechanism could carry it.
- The other estate nodes still have v0.1 installed.
