---
name: build-phase
description: Show where a BRAINS Build Platform project is in its lifecycle (Discover, Define, Design, Build, Launch, Operate), what the current phase must deliver, and run the stage gate that moves it to the next phase. Use for "what's next", "are we ready to launch", "move to build".
---

# Lifecycle phases and stage gates

## See where the project is

```bash
bbp phase status --json
```

Returns the phase, its purpose, the persona that leads it, and its exit checklist.

## Work the phase

Spawn the lead and the specialists the phase calls for (only those in the project's profile):

| Phase | Lead | Also involve | Produces |
|---|---|---|---|
| Discover | `build-product-owner` | `build-business-analyst` | Problem statement, `docs/business-case.md`, risks, a go decision |
| Define | `build-product-owner` | `build-privacy-legal-sme`, `build-growth-sme` | Deliverables with acceptance, out-of-scope list, data and obligations identified |
| Design | `build-solution-architect` | `build-security-sme` (threat model), `build-ux-accessibility-sme`, `build-privacy-legal-sme`, `build-devops-sme` | `docs/architecture.md`, decisions, journeys, data map |
| Build | `build-dev-orchestrator` | the executors and reviewers, through `/build-package` and `/build-dispatch` | Deliverables done through their gates |
| Launch | `build-devops-sme` | `build-sre-sme`, `build-docs-sme`, `build-support-lead`, `build-governance-lead` | Release, tested restore, monitoring, support switched on, published terms |
| Operate | `build-support-lead` | `/build-support` | Tickets, incidents, maintenance, reports |

Phase work that changes files is packaged like any other work: `bbp package ... --phase design`.

## Move to the next phase

1. Ask `build-governance-lead` to check each exit item against evidence.
2. Show the user the checklist with, for each item, **met** (and the evidence) or **not met**.
3. The user decides. An item can be waived only with a reason. Then, and only on the user's explicit approval:

```bash
bbp phase advance --by user:<name> --met problem --met model --met go \
  --waive "risks:internal tool, no external exposure" --json
```

The CLI refuses unless every item is met or waived and `--by` is a person. The decision is written to the ledger.

Adopting existing work: `bbp phase set --to operate --by user:<name> --reason "product is already live"`.

## Don't

- Don't advance a phase yourself, and don't mark an item met without evidence you can point to.
- Don't treat a waiver as routine. Each one appears in the evidence pack with its reason.
