---
name: build-loop
description: Run pre-authorised mechanical work unattended — every `autonomy=auto` tier-1 work package in order, each through dispatch, submit, review and close. Stops at the first failure.
---

# Auto-dispatch the queue

Use only when the user asks for it ("run the loop", "burn down the auto queue"). The loop changes code and runs tests without confirming each step; the boundary is the `autonomy=auto` flag, which the user set at packaging and which the CLI allows only for tier-1, low-risk, untagged work.

## Run

```bash
bbp loop --root . --limit 5 --json
```

**Response has `"session_driven": true`** (the project's mechanical work runs on a subagent): work through `queue` in order. For each package, follow `/build-dispatch` steps 2 to 5 without pausing:

1. `bbp dispatch --wp <id> --json`, spawn `build-mechanic` with the brief.
2. `bbp submit --wp <id> --model haiku --json`.
3. Spawn `build-dev-orchestrator` (orchestrator review), then `build-qa-sme`.
4. `bbp complete --wp <id> --json`.

**Stop at the first failure** — a blocker from the mechanic, out-of-scope files, failing tests, a `fail` verdict, or a refused `complete`. Leave that package as it is, do not start the next one, and report.

**Otherwise** (local engine): the CLI ran the queue itself. `dispatched` lists what was applied and `stopped_at` names the package that stopped it. Reviews still apply: run step 3 and 4 above for each dispatched package.

`bbp loop --dry-run` shows the queue without running anything.

## Report

Which packages closed, which one stopped the loop and why, and what the user needs to decide.

## Don't

- Don't retry a failed package inside the loop, and don't skip it to keep going.
- Don't widen the queue: tier-2, risky or tagged work is never run here.
