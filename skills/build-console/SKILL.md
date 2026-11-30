---
name: build-console
description: Generate the BRAINS Build Platform web console — one self-contained page showing the whole project: lifecycle phase, what needs attention, work packages with their gates, governance controls and overrides, the support queue, and the team. Use for "show me the console", "open the build view", "PMO view", "support portal".
---

# Web console

```bash
bbp console --root . --json
```

Writes `.brains-build/dashboards/console.html` and prints its path. The page is a single file with no external requests, so it can be opened locally, served from any static host, or sent to someone.

Across every registered project:

```bash
bbp console --portfolio --json
```

## Tabs

- **Overview:** what needs attention first, then headline figures and deliverable progress.
- **Delivery:** work packages with a gate strip each, and the current phase's exit checklist.
- **Governance:** controls, framework references, overrides, phase approvals, recent ledger activity, cost by persona and model.
- **Support:** ticket queue against targets, incidents, maintenance schedule.
- **Team:** the profile's personas and what each has executed.

## When to regenerate

The page is a snapshot. Regenerate after state changes when the user is watching it; `bbp dashboard` remains the quick markdown view.

## Don't

- Don't edit the HTML; change the data through the CLI and regenerate.
