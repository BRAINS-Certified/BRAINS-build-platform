---
name: build-status
description: Read-only status query for the active build project. Project-level summary, a specific WP, or a specific persona.
---

# Build status

## Flow

For project summary:

```bash
bbp status --root . --json
```

For a specific WP:

```bash
bbp status --root . --wp WP-XXXX --json
```

For a specific persona's activity: grep the audit files.

```bash
Get-ChildItem .brains-build\audit\*.md | Select-String -Pattern "Persona:.*<persona-id>"
```

## Output

Always quote concrete values from the CLI output. Don't paraphrase the JSON shape; show counts.

## When the question is bigger than the numbers

This verb is a snapshot. If the user wants a read rather than a value ("are we on track", "what has this cost", "why is this slipping"), spawn `build-pmo-lead` on top of this output. It owns tracking and cost, and reports to the user rather than to the Dev Orchestrator. Do not write that judgement yourself from the JSON.
