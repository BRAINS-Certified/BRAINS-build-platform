# Governance

How the Build Platform keeps a project provable, and what an auditor gets.

## The question it answers

For any change in a product built with the platform, you can show:

1. **What** was asked for (deliverable, acceptance criteria, files in scope).
2. **Who or what** did it (agent, model, tier, autonomy setting).
3. **Who checked it** (a recorded verdict per gate, from someone other than the author).
4. **Who approved it**, where a person had to.
5. **What was waived**, by whom and why.
6. **That none of the above was edited afterwards.**

## The ledger

`.brains-build/ledger.jsonl` has one JSON record per line:

| Field | Meaning |
|---|---|
| `seq` | Record number, starting at 1, no gaps |
| `at` | UTC time |
| `actor` | Agent id, or `user:<name>` for a person |
| `kind` | What happened (see below) |
| `wp_id` | Work package, where relevant |
| `data` | Details |
| `prev` | SHA-256 of the previous record |
| `hash` | SHA-256 of this record (all fields except `hash`, canonical JSON) |

Record kinds: `project.initialized`, `wp.created`, `wp.state`, `wp.edited`, `audit`, `gate.verdict`, `override`, `decision`, `phase.advanced`, `phase.set`, `governance.enforcement`, `evidence.exported`, and `support.*` for tickets, incidents and maintenance.

`bbp govern verify` re-computes every hash, checks the numbering and the links, and re-hashes each file the ledger vouches for (audit entries and incident reviews). It reports the record where any problem starts and exits non-zero.

### Limits, stated plainly

- The chain shows that a record was not changed, removed or reordered after it was written. Someone with write access could still replace the whole file with a new, consistent one. To guard against that, hold the head hash somewhere else: `bbp govern anchor` commits the ledger to git, and every evidence pack records the head hash.
- `actor` is what the caller declared. The platform checks the *shape* of an actor (a human approval must be `user:<name>`; an author cannot review their own work) but it does not authenticate people. If you need that, run the approval commands from an environment that sets `BBP_ACTOR` from a real identity, such as CI with signed commits.
- Work closed before the ledger existed has no records. It is reported as pre-ledger, not as compliant.

## Gates

A work package's gates are derived from its tier, risk and sensitivity tags (`bbp gate status --wp WP-X`). Verdicts are `pass`, `advisory` (passes, with findings to follow up) or `fail`.

Enforced by the command:

- `complete` refuses while a gate is missing or failed.
- `gate record` refuses a verdict from the agent that executed the work.
- `gate record --gate human-approval` refuses anyone who is not `user:<name>`.
- `submit` refuses changes outside the work package's declared files.
- Sending work back for rework makes earlier verdicts stale.
- `transition --to done` is refused on outstanding gates.
- `package --autonomy auto` is refused for tier 2, for medium or high risk, and for tagged work.

Overrides exist because real projects need them. An override needs a person and a reason, is written to the ledger, lowers the affected control in `govern status`, and appears on the dashboard, the console and the evidence pack.

## Stage gates

Each phase has an exit checklist (`bbp phase status`). `bbp phase advance` needs every item marked met or waived-with-reason, and a named person. The record keeps who approved, what was met and what was waived.

## Controls

`bbp govern status` measures fourteen controls against the project's own records:

| Control | What it checks |
|---|---|
| BBP-01 | Ledger chain intact and recorded files unchanged |
| BBP-02 | Every work package names a deliverable and acceptance criteria |
| BBP-03 | Completed work has a passing independent review |
| BBP-04 | Completed work has a passing acceptance-test verdict |
| BBP-05 | Sensitive work has a passing security review |
| BBP-06 | High-risk work has a named person's approval |
| BBP-07 | Every override has an actor and a reason |
| BBP-08 | Decisions are recorded |
| BBP-09 | Audit entries name the model that did the work |
| BBP-10 | Work touching personal data has a privacy review |
| BBP-11 | Phase changes were approved by a named person |
| BBP-12 | Support tickets are triaged and within target |
| BBP-13 | Resolved incidents have a written review |
| BBP-14 | Scheduled maintenance is in date |

The mapping from each control to framework clauses is in `src/build_platform/data/controls.yml`: ISO/IEC 27001:2022 Annex A, ISO/IEC 42001:2023 Annex A, SOC 2 Trust Services Criteria, ASD Essential Eight, the Australian Privacy Principles, NIST AI RMF 1.0 and NIST SP 800-218 (SSDF).

**The mapping is the platform's own.** It tells an assessor where to look. It is not a certification, and it has not been reviewed by an accredited assessor. Have it reviewed before you rely on it in a formal audit.

## The evidence pack

`bbp govern evidence` writes a folder that can be read without the platform:

| File | Contents |
|---|---|
| `README.md` | Integrity result, control status, clause references, overrides |
| `controls.json` | The full assessment |
| `traceability.csv` / `.json` | One row per work package: requirement, executor, model, gates, verdicts, overrides |
| `phases.json` | Phase approvals and waivers |
| `ledger.jsonl` | The ledger |
| `audit/` | One entry per dispatch |
| `support/` | Ticket, incident and maintenance registers; incident reviews |
| `decisions.md`, `deliverables.yml`, `project.yml`, `work-packages.jsonl` | Source records |
| `MANIFEST.json` | SHA-256 of every file in the pack, the ledger head hash, the git commit |
