---
name: build-govern
description: Governance for a BRAINS Build Platform project — verify the tamper-evident ledger, measure the controls, list overrides, and export an evidence pack mapped to ISO 27001, ISO 42001, SOC 2, Essential Eight, the Australian Privacy Principles, NIST AI RMF and NIST SSDF. Use for "are we audit-ready", "export evidence", "what was overridden", "has anything been tampered with".
---

# Governance

## Check integrity

```bash
bbp govern verify --root .
```

Walks the hash chain and re-hashes every file the ledger vouches for (audit entries, incident reviews). Exit 1 means something was changed after the fact; report the record number and stop. Do not try to repair the ledger.

## Measure the controls

```bash
bbp govern status --root . --json
```

Fourteen controls, each `met`, `partial`, `not-met` or `n/a`, with the finding behind it. For a full read, spawn `build-governance-lead`: it traces each gap to the work packages or tickets responsible and says what would close it.

## Export an evidence pack

```bash
bbp govern evidence --root . --json
```

Writes `.brains-build/evidence/<timestamp>/`: a readable summary, the control assessment with clause references, the traceability matrix (requirement → work package → who built it → who reviewed it → who approved it), the override register, phase approvals, the ledger, the audit entries, the support registers, and a manifest of file hashes.

If the project is a git repository, also run `bbp govern anchor` so the ledger's head hash is held in git history, outside the file itself.

## Turn enforcement on for an older project

```bash
bbp govern enable --root . --by user:<name>
```

Only on the user's instruction. Work closed before this has no gate records and is reported as pre-ledger.

## What to tell the user

- Lead with integrity, then anything not met, then overrides.
- The clause mapping is the platform's own guide to where evidence lives. It is not a certification and has not been assessed; say so when citing a clause.
- The ledger shows the record was not altered afterwards. It relies on being committed or anchored somewhere else to guard against the whole file being replaced.

## Don't

- Don't describe a control as met because the process should have ensured it. Report what the records show.
- Don't edit, reorder or "fix" `ledger.jsonl`.
