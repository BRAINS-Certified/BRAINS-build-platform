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

   For more than three packages, write them to one YAML file and create them together. Every entry is checked before any is written, and entries can depend on each other by `key`, so order and renumbering are not your problem:

   ```yaml
   - key: decide-merges
     title: Decide which Dependabot PRs are safe to merge
     workstream: devops
     deliverable: D-debt
     tier: 2
     executor: build-devops-sme
     spec: "..."
     files: [docs/debt/merge-decision.md]
     accept: ["Every open PR is listed with a decision"]
   - key: do-merges
     title: Merge the approved PRs
     depends_on: [decide-merges]
     approve_before_start: true
     sensitive: [deps, public]
     # ...same required fields
   ```

   ```bash
   bbp package --root . --from-file plan.yml --dry-run --json   # check
   bbp package --root . --from-file plan.yml --json             # create
   ```

5. **Standing facts.** Anything every executor and reviewer needs that is not in the code (which repos are live, which are public, naming rules, what "latest run" means) goes in once, and every brief includes it:

   ```bash
   bbp facts add --root . "Public repos: BRAINS-A11Y, BRAINS-template-repo"
   bbp facts show --root .
   ```

   Do not write "see the lists in the brief" in a spec unless the list is in the standing facts or in that spec.

6. **Refresh:** `bbp dashboard --root . --json`.

## What the flags decide

| Flag | Effect |
|---|---|
| `--tier 1` | Mechanical work (at most 3 files, one transformation, no design decision). Gates: orchestrator review, QA |
| `--tier 2` | Judgement work. Gates: code review, QA |
| `--sensitive auth\|data\|secrets\|deps\|infra` | Adds the security gate |
| `--sensitive pii\|payments` | Adds security and privacy gates |
| `--sensitive ai` / `ui` / `architecture` | Adds the AI, accessibility or architecture review |
| `--sensitive public` | Outward-facing work (public repos, anything published or sent): adds a named person's approval |
| `--risk high` | Adds a named person's approval (`regulated` profile: also `medium`) |
| `--gate <name>` | Adds any gate explicitly |
| `--approve-before-start` | A named person must agree before the work starts, not only before it closes |
| `--file` | Exact path, a folder (`docs/debt/`) or a pattern (`docs/*.md`). Keep clones of other repos outside the project folder |
| `--phase` | Defaults to the project's current phase. Pass `--phase build` for clean-up or already-defined work while the project is earlier |
| `--autonomy auto` | Unattended via `/build-loop`. Tier 1, low risk, no tags only; the CLI refuses otherwise |

Under-tagging removes a check. When unsure whether a tag applies, apply it.

## Editing later

```bash
bbp edit --root . --wp WP-0007 --risk high --reason "touches production" --json
bbp edit --root . --wp WP-0007 --append-spec "Carried from WP-0003: <finding>" --json
```

Every edit and its reason is in the ledger.

## Who can execute and who can review

- `bbp persona list --root . --profile-only` shows the agents in this project's profile.
- The executor can never give a verdict on their own package. If `build-qa-sme` does the work, another agent (normally `build-code-review-sme`) gives the `qa` verdict; the same holds for any reviewer who is also the executor.
- An agent outside the profile (an estate agent, a custom persona) can be named as executor; the CLI warns and carries on.
- A workstream that is not yet declared is added the first time a package uses it.
- A known failure to diagnose and fix, whose acceptance reads "bug X no longer reproduces", goes to `build-debug-sme` (workstream `debug`), even when the fix will land in backend or frontend code. If the cause is known it is an implementation package; if it is not, it is a diagnosis package.
- Review roles (`build-code-review-sme`, `build-security-sme` and the other gate reviewers) belong in `--consult`, not `--executor`.

## Don't

- Don't write `work-packages.jsonl` yourself.
- Don't set `--autonomy auto` unless the user asked for unattended running.
- Don't assign a persona outside the project's profile without saying so to the user.
