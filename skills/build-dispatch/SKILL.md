---
name: build-dispatch
description: Run a BRAINS Build Platform work package end to end — dispatch it to its executor, submit the result, have the reviewers record their gate verdicts, and close it once every gate has passed.
---

# Dispatch a work package

Five steps. Each is one command or one agent spawn, and each writes to the ledger.

## 1. Pick

"Dispatch next" → `bbp status --next --json`, take the first `ready` package. Otherwise use the id given.

## 2. Dispatch

```bash
bbp dispatch --root . --wp WP-XXXX --json
```

The response tells you what to do next and lists `required_gates`.

| Response | Do |
|---|---|
| `"brief": "<path>"` and a `persona` or tier 2 | Spawn that persona with the Agent tool, giving it the brief path. Tier 1 uses `build-mechanic`; tier 2 uses the package's executor. |
| `"engine": "local"`, `"diff": "<path>"` | A local model produced a diff. Spawn `build-dev-orchestrator` to review it; on approval run `bbp apply --root . --wp WP-XXXX --json` and skip to step 4 (apply does the submit). If rejected: `bbp reject --wp WP-XXXX --reason "..." [--retier]`. |

If the executor reports a blocker instead of a result, stop and tell the user. Do not work around it.

## 3. Submit

```bash
bbp submit --root . --wp WP-XXXX --model <model the executor ran on> --json
```

Checks the change stayed inside the package's files, runs the project's tests, and moves the package to `in_review`.

- **Out-of-scope files (exit 4):** revert them, or add them with `bbp edit --wp WP-XXXX --add-file <path>` if they belong. `--allow-out-of-scope` exists but is an override; use it only on the user's say-so.
- **Tests failed (exit 5):** the package is `blocked`. Show the user the output.
- **Several packages at once:** packages with no dependency on each other can run in the same folder. A change inside another started package's files is listed under `other_packages` and left to that package; only files no package owns are refused. Check the exit code, not only the printed text.

## 4. Review

Spawn the reviewer for each gate in `required_gates`. Each reviewer records its own verdict; you do not record verdicts for them.

| Gate | Reviewer | If that persona did the work |
|---|---|---|
| `orchestrator-review` | `build-dev-orchestrator` | — |
| `code-review` | `build-code-review-sme` | — |
| `qa` | `build-qa-sme` | — |
| `security` | `build-security-sme` | — |
| `privacy` | `build-privacy-legal-sme` | — |
| `accessibility` | `build-ux-accessibility-sme` | `build-frontend-sme` reviews |
| `ai-safety` | `build-ai-sme` | `build-security-sme` reviews |
| `architecture` | `build-solution-architect` | `build-dev-orchestrator` reviews |
| `human-approval` | the user | see below |

Order: code review (or orchestrator review) first; then QA, security, privacy, accessibility and AI reviews in parallel in one message.

**Which verdict:** `pass` = nothing to fix. `advisory` = passes, with findings that may be left or carried into a later package. `fail` = at least one finding must be fixed in this package. A reviewer who writes "must fix" records `fail`, not `advisory`. To carry an advisory finding forward: `bbp edit --wp <later WP> --append-spec "Carried from WP-XXXX: <finding>" --reason "<why>"`.

**A `fail` verdict:** send the package back with `bbp transition --wp WP-XXXX --to defined --by build-pmo-lead --reason "<gate> failed" --failure`, and dispatch again. `--failure` counts the failed attempt toward Debug SME escalation. Do not write anything under `.brains-build/` by hand: the next brief pulls every earlier finding from the ledger, for the executor and the reviewers alike. Earlier verdicts no longer count.

**A package that keeps coming back:** `dispatch` and `bbp gate status` show how many times it has been sent back and warn at three. Stop and check the spec before another round: is it asking for something that is still true and still needed? Narrow it with `bbp edit --wp WP-XXXX --spec "<new>" --reason "<why>"`, split it, or ask the user.

**Debug SME escalation (exit 7):** after two counted failures, `dispatch` refuses with exit 7: the problem is probably not the one being solved. Failed tests at `submit` count on their own; failed gates count through `--failure` above. Re-assign and dispatch again, then brief `build-debug-sme` with both failure records. It returns a diagnosis, not a retry:

```bash
bbp edit --root . --wp WP-XXXX --executor build-debug-sme --reason "two failed attempts"
bbp dispatch --root . --wp WP-XXXX --json
```

`--force` bypasses the refusal; use it only when the failures were environmental (a service down, a dirty tree). If the Debug SME reports the cause as unproven, block the package with its diagnosis and tell the user.

**Approval before the work starts:** a package created with `--approve-before-start` cannot be dispatched (exit 6) until the user agrees in this conversation and you record it: `bbp gate approve-start --wp WP-XXXX --by user:<name> --notes "<what they agreed to>"`.

**`human-approval`:** summarise for the user what changed, what each reviewer found, and the risk. Only when they approve in this conversation:

```bash
bbp gate record --root . --wp WP-XXXX --gate human-approval --verdict pass --by user:<name> --notes "<what they approved>"
```

## 5. Close

```bash
bbp gate status --root . --wp WP-XXXX --json
bbp complete --root . --wp WP-XXXX --json
```

`complete` refuses (exit 6) while any gate is missing or failed. Then `bbp dashboard --root . --json`.

## Autonomy

- `manual`: confirm with the user before steps 2, 3 and 5.
- `review-on-complete`: run steps 2 to 4 without stopping; ask before 5.
- `auto`: `/build-loop` runs all five for tier-1 work and stops at the first failure.

## Don't

- Don't close a package any other way than `bbp complete`.
- Don't pass `--override` unless the user explicitly tells you to, with their name and a reason.
- Don't let the executor review its own work, and don't rerun a reviewer hoping for a different verdict.
