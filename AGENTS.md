<!-- cspell:ignore birdeye -->
# BirdEye MCP agent operating instructions

## Architecture & authority boundaries

- **Oracle (`/srv/BirdEye_MCP/current`)** is the authoritative BirdEye provider for governance, task ledger, execution receipts, and memory.
- **MAIN and MINI** are consumer / execution endpoints. Neither machine holds authority over BirdEye's ledger or completion gates.
- **MAIN has no Git access** (Git access has been removed). Run Git-free verification and manifest checks on MAIN, and keep `git_enabled: false` for non-Git roots.
- **Deferred verification:** When a remote execution endpoint (`main` or `mini`) returns a `PROVEN` / `PASS` receipt with deferred ledger contract verification, Oracle evaluates the contract locally against its own `ProjectLedger`. Only genuinely unmet requirements open owed items or block `ledger_complete`.
- **LBE lifecycle availability:** Use the existing LBE intelligence dynamically across task initiation, investigation, reasoning, planning, execution, failure recovery and completion. Use it to establish current truth and applicable rules before consequential action. Preserve independent agent reasoning and the existing authorization/execution boundary; do not treat the read-only LBE adapter as completion authority or invent duplicate governance infrastructure.

## MAIN checkout

Follow `README.md` and run `python -B verify.py` from the application root.
Use `WORKSPACE_MANIFEST.json` on MAIN and `../INSTALLATION_MANIFEST.json` on Oracle.
Keep active code under `source/`, UI assets under `ui/`, and host settings under `config/`.
Review drift, test, and update the manifest alongside intentional file changes.
Keep local data local and preserve each host's own settings. Use
`docs/ARCHITECTURE_CONTRACT.md` for architecture, `docs/LOCAL_COMPLETION_STATUS.md`
for local task state and handoffs, and `tests/` for BirdEye regressions.
The operational manifest, acceptance, and template paths below belong to
the separate operational-record workspace. Rely on active workspace sources
rather than importing or running historical recovery copies to fill missing paths.

## Separate operational-record workspace only

The remaining instructions apply when working in that separate workspace.

### Read before acting

Every agent or CLI session must read:

1. `README.md`
2. `MANIFEST.md`
3. `WORKSPACE_STATE.json`
4. `evidence/acceptance/main-pc-reconciliation-2026-11-24.md`
5. Relevant files under `decisions/`, `patterns/`, `known-issues/`, `runbooks/`, and `changes/`

Treat `.tmp/` and chat history as non-authoritative reference material only.

## Execution order

1. Inspect current truth and preserve historical evidence.
2. State the objective and identify affected machine/system.
3. Record or update the task state before implementation.
4. Implement the smallest complete change.
5. Run targeted validation.
6. Record evidence, unresolved issues, and follow-up work.
7. Write a concise handoff using `changes/HANDOFF_TEMPLATE.md`.

## Repository boundary

- The separate operational-record workspace is strictly for evidence and documentation—not the active BirdEye service source or MCP server implementation.
- Registered scripts, scheduled tasks, OCI resources, credentials, DNS, tunnels, services, mounts, and remote resources remain external unless the user explicitly authorizes the mutation.
- Keep `local-runtime/birdeye_audit_script.ps1` unexecuted.

## Evidence rules

- Keep Main PC and Mini Laptop evidence separate.
- Include machine identity, UTC timestamp or confirmed offset, source, and exact result.
- Preserve exact failures and timestamps.
- Report transport errors literally—do not paraphrase them as success.
- Treat configuration, resolved names, open ports, and task result `0` as partial signals, not proof of successful effect.
- When new evidence supersedes an older claim, add a dated reconciliation addendum rather than rewriting history.
- Update `MANIFEST.md` and the relevant acceptance summary for every indexed record.

## Secret rules

- Keep API keys, bearer tokens, private keys, OCI signer material, passwords, and authorized-key contents out of outputs, logs, and files.
- Treat previously exposed credentials as compromised until revocation or rotation evidence exists.
- Prefer references and secret managers over plaintext environment files.
- Keep secret values out of Markdown, JSON, logs, source, screenshots, and handoff records.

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
