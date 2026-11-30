---
name: build-init
description: Initialize a new BRAINS Build Platform project. Interactive wizard that sets the profile (team size and gate strictness), the starting lifecycle phase, and writes project, deliverables, workstreams and config under .brains-build/ in the current directory.
---

# Start a project

Run once per project. The CLI refuses if `.brains-build/` already exists.

## Flow

1. **Confirm the directory** with the user: an empty folder, a fresh repository, or an existing product being adopted.
2. **Ask, one question at a time:**
   - Name (short slug) and mission (one sentence; push back if it needs two).
   - **Profile:**
     - `starter` — small-business concept, internal tool or prototype
     - `standard` — a product with real customers and data
     - `saas` — multi-tenant paid service: sign-up, billing, uptime, support
     - `regulated` — health, finance, government or certified work; people approve more
   - **Starting phase:** `discover` for a new idea; `build` if the what and how are already settled; `operate` when adopting a live product for support.
   - Stack, and constraints (absolutes such as "must run offline", not preferences).
   - 3 to 5 deliverables: id (`D-auth`), title, one-line why, at least one acceptance criterion.
   - The command that runs the project's tests.
3. **Spawn `build-product-owner`** with the answers. It returns deliverables shaped to the schema; show them to the user and accept edits.
4. **Run:**

   ```bash
   bbp init --root . --name "<name>" --mission "<mission>" \
     --profile standard --phase discover \
     --stack "<stack1>" --stack "<stack2>" --constraint "<c1>" \
     --deliverable "D-x:Title:Why:Acceptance1;Acceptance2" \
     --test-command "pytest" --json
   ```

5. **Show the result:** the profile's active personas and the next step (`/build-phase`).

## Options worth knowing

- `--tier1-engine subagent` (default): mechanical work is done by the `build-mechanic` subagent. Nothing else to install.
- `--tier1-engine local`: mechanical work goes to a local model behind an Ollama-compatible endpoint, configured in `.brains-build/config.yml`. Free and private; the server must be running.
- Gate enforcement is on for every new project. Projects created before v0.2 stay advisory until `bbp govern enable --by user:<name>`.

## Don't

- Don't write the state files yourself; the CLI validates them and starts the ledger.
- Don't skip the Product Owner, even when the input looks clean.
- Don't pick the profile for the user. Recommend one and say why.
