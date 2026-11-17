---
name: build-package
description: Break a deliverable into work packages. Spawns the Dev Orchestrator to decompose, tier and risk-tag the work, then writes each package through the CLI.
---

# Define work packages

## Flow

1. **Confirm the target** deliverable id.
2. **Spawn `build-dev-orchestrator`** with the deliverable id and the project root. It reads the context and returns one `bbp package` command per work package.
3. **Show the user the proposed list**: title, executor, tier, risk, sensitivity tags, autonomy, and the gates each will need. Accept edits.
4. **Run each command:**

```bash
bbp package --root . --title "<imperative title>" --workstream backend --deliverable D-auth \
  --tier 2 --executor build-backend-sme --spec "<precise spec, one line>" \
  --file "src/auth/login.py" --accept "tests pass" --accept "wrong password returns 401" \
  --risk medium --sensitive auth --sensitive pii --phase build --autonomy manual --json
```

5. **Refresh:** `bbp dashboard --root . --json`.

## What the flags decide

| Flag | Effect |
|---|---|
| `--tier 1` | Mechanical work (at most 3 files, one transformation, no design decision). Gates: orchestrator review, QA |
| `--tier 2` | Judgement work. Gates: code review, QA |
| `--sensitive auth|data|secrets|deps|infra` | Adds the security gate |
| `--sensitive pii|payments` | Adds security and privacy gates |
| `--sensitive ai` / `ui` / `architecture` | Adds the AI, accessibility or architecture review |
| `--risk high` | Adds a named person's approval (`regulated` profile: also `medium`) |
| `--gate <name>` | Adds any gate explicitly |
| `--autonomy auto` | Unattended via `/build-loop`. Tier 1, low risk, no tags only; the CLI refuses otherwise |

Under-tagging removes a check. When unsure whether a tag applies, apply it.

## Editing later

```bash
bbp edit --root . --wp WP-0007 --risk high --json
```

## Don't

- Don't write `work-packages.jsonl` yourself.
- Don't set `--autonomy auto` unless the user asked for unattended running.
- Don't assign a persona outside the project's profile.
