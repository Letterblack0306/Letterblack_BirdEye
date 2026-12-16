# BirdEye MCP agent operating instructions

## MAIN checkout

Follow README.md and run `python -B verify.py` from the application root.
Use WORKSPACE_MANIFEST.json on MAIN and ../INSTALLATION_MANIFEST.json on Oracle.
Keep code under source/, UI assets under ui/, and host settings under config/.
Review drift, test and update the manifest alongside intentional file changes.
Never deploy local data or overwrite another host's settings. Use
docs/ARCHITECTURE_CONTRACT.md for architecture, docs/LOCAL_COMPLETION_STATUS.md
for local task state and handoffs, and tests/ for BirdEye regressions.
The operational manifest, acceptance and template paths below belong to
the separate operational-record workspace. Never import or run historical
recovery copies to fill missing paths.

## Separate operational-record workspace only

The remaining instructions apply when working in that separate workspace.

### Read before acting

Every agent or CLI session must read:

1. `README.md`
2. `MANIFEST.md`
3. `WORKSPACE_STATE.json`
4. `evidence/acceptance/main-pc-reconciliation-2026-11-24.md`
5. Relevant files under `decisions/`, `patterns/`, `known-issues/`, `runbooks/`, and `changes/`

Do not assume that `.tmp/` or chat history is authoritative.

## Execution order

1. Inspect current truth and preserve historical evidence.
2. State the objective and identify affected machine/system.
3. Record or update the task state before implementation.
4. Implement the smallest complete change.
5. Run targeted validation.
6. Record evidence, unresolved issues, and follow-up work.
7. Write a concise handoff using `changes/HANDOFF_TEMPLATE.md`.

## Repository boundary

- `C:\Birdeye_MCP` is an operational-record and evidence workspace.
- It is not the active BirdEye service source or MCP server implementation.
- Registered scripts, scheduled tasks, OCI resources, credentials, DNS, tunnels, services, mounts, and remote resources remain external unless the user explicitly authorizes the mutation.
- Do not execute `local-runtime/birdeye_audit_script.ps1`.

## Evidence rules

- Keep Main PC and Mini Laptop evidence separate.
- Include machine identity, UTC timestamp or confirmed offset, source, and exact result.
- Preserve exact failures and timestamps.
- Never paraphrase a transport error as success.
- Configuration, resolved names, open ports, and task result `0` are not proof of successful effect.
- When new evidence supersedes an older claim, add a dated reconciliation addendum rather than rewriting history.
- Update `MANIFEST.md` and the relevant acceptance summary for every indexed record.

## Secret rules

- Never display or copy API keys, bearer tokens, private keys, OCI signer material, passwords, or authorized-key contents.
- Treat previously exposed credentials as compromised until revocation or rotation evidence exists.
- Prefer references and secret managers over plaintext environment files.
- Never add secret values to Markdown, JSON, logs, source, screenshots, or handoff records.

## Editing rules

- Use existing patterns and stable IDs.
- Make surgical changes only.
- Keep Markdown factual and concise.
- Use ISO-8601 timestamps with `+04:00` for Main PC observations unless evidence proves a different offset.
- Keep JSON valid and deterministic.
- Use repository-relative links in workspace Markdown.
- For UI changes, preserve source/public parity unless the public copy intentionally contains its own deployable manifest.

## Validation

No application build or service test suite exists at the root workspace.

For documentation-only changes:

- validate JSON with a parser,
- validate links and cross-references,
- verify manifest indexing,
- verify no secret values or unapproved commands were introduced.

For UI or code changes:

- run the smallest relevant test,
- verify source/public copies remain synchronized where required,
- inspect the diff,
- verify the required user-facing behavior,
- record exact pass/fail evidence.
