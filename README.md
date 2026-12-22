# Letterblack BirdEye

BirdEye is Letterblack's local evidence and workspace gateway for agents. It gives clients one bounded interface for discovering configured workspaces, inspecting current indexed state, retrieving historical context, resolving skills/knowledge, and performing governed workspace-scoped execution.

BirdEye runs locally. Its source-root registry starts empty: add only the directories you choose in Control Center > Configuration. Configuration changes persist in BirdEye's local configuration; registering a path does not move or modify its source files.

BirdEye is **not** the reasoning agent and its memory is **not** authoritative truth. The calling agent owns reasoning. BirdEye supplies evidence, capabilities, policy boundaries, execution surfaces, and receipts.

## Start here

BirdEye's canonical checkout and running service live on Oracle at `/srv/Birdeye_MCP/current` (mapped over SMB as `\\10.78.0.1\Birdeye_MCP\current` / `O:\current`).
Read the [architecture contract](docs/ARCHITECTURE_CONTRACT.md) and [local status](docs/LOCAL_COMPLETION_STATUS.md).
Run from the canonical application root (`/srv/Birdeye_MCP/current` on Oracle). Skip startup if `birdeye-mcp.service` is already running.

```powershell
.\.venv\Scripts\python.exe -m http_mcp_server
```

Open [Control Center](http://127.0.0.1:8766/apps/birdeye-control/) and choose
local roots under Configuration. Connect clients to `http://127.0.0.1:8766/mcp`.
Verify in a second terminal.

```powershell
.\.venv\Scripts\python.exe tools/smoke_birdeye_http.py
.\.venv\Scripts\python.exe -m pytest -q
```

The smoke checks MCP initialization, required tools and status. Configured data,
policy enforcement and restart recovery require separate checks.
See [component documentation](docs/README.md) for maintenance.

## Workspace and installation workflow

Oracle owns the canonical source and running release at `/srv/Birdeye_MCP/current`
(SMB share `\\10.78.0.1\Birdeye_MCP\current`, mapped as `O:\current`). Run commands
from the application root. The HTTP entry point stays `python -m http_mcp_server`.
Use `python -m source.mcp.mcp_server --stdio` for the existing stdio transport and
`python agent.py --help` for the CLI.

| Location | What belongs here |
| --- | --- |
| `source/core`, `source/mcp` | Ledger, loops, MCP tools and dispatch |
| `source/workspace`, `source/evidence` | Identity, governed execution, receipts and evaluation |
| `source/indexing`, `source/adapters` | EYES, watchers, projections and external integrations |
| `source/control`, `ui/` | Control Center API, pages, styles and modules |
| `config/` | Host-owned registry, governance, projections, ports and EYES settings |
| `lbe_system/`, `bridge/`, `browser_relay/` | Existing embedded package and independently launched components |
| `Plan/`, `docs/` | Historical plans and current documentation |
| `tools/`, `tests/` | Maintenance and automated acceptance |
| `state/`, `eye_Databa/` | Machine-local evidence, databases and indexes |

1. Run `python -B verify.py` before editing. Check drift against Git and the
   current owner. Never refresh to hide unexpected changes.
2. Edit the owning component on MAIN. Keep new modules in the matching
   package. Check imports and consumers, then run `python -B -m pytest tests`.
3. After reviewing the diff, run `python -B verify.py --refresh` on MAIN.
   Review `WORKSPACE_MANIFEST.json` with the source changes. Include new files in Git.
4. Stage only manifest-listed product files for release. Omit editor files
   and the workspace manifest. Preserve the installation's own config, state,
   environment, private bridge settings and databases. Test before cutover.
5. On Oracle run `../.venv/bin/python -B verify.py --installed` from
   `/srv/Birdeye_MCP/current`. Compare the shared source digest with MAIN.
   Refresh the parent `INSTALLATION_MANIFEST.json` with `--installed --refresh`
   only after the release files have been independently checked. Run the HTTP
   smoke test and confirm that the service uses this directory.

Both manifests inventory paths and owners. Immutable files use SHA-256.
Host settings are validated as JSON objects without recording values.
Machine-local state, credentials and caches are outside the source hash.
Oracle's parent `state/` holds the existing service lock and endpoint.
Application records stay in `current/state/`. The recovered December 7
manifest remains historical planning evidence in `docs/`.

## Core model

```text
Agent / MCP client
        |
        v
BirdEye MCP
        |
        +--> configured workspace roots / current source evidence
        +--> workspace identity + indexed file metadata / hashes
        +--> memory and prior actions (historical context)
        +--> configured knowledge / skills (reference and procedure)
        +--> local LBE Guard Inspector capabilities under BirdEye authority
        +--> governed workspace execution
        +--> execution evidence / receipts
```

## LBE integrated locally

The repository root is the canonical local BirdEye implementation.
Recovery snapshots are stored outside the checkout. LBE is included through the
`lbe_system/integration.py` adapter and `lbe_system/source/` package; it is not
a separate service that BirdEye depends on.

BirdEye exposes five LBE MCP tools: `lbe_status`, `lbe_workspace_profile`,
`lbe_evidence_search`, `lbe_guard_run`, and `lbe_memory_search`. Workspace
selection requires an enabled BirdEye workspace root. Profile signal reads and
guard corroboration use BirdEye's `inspect_file`; indexed evidence search uses
BirdEye's `search_workspace`. The historical LBE memory archive is opened
read-only and remains historical evidence; it is not current workspace truth
or model weights. Control Center Diagnostics surfaces local LBE status through
the existing modular API.

BirdEye remains local. The LBE integration does not add an Oracle fallback,
create a second root registry or index, or grant access beyond BirdEye's
existing governance.

Evidence precedence is intentionally conservative:

```text
live runtime evidence
> current workspace/source
> repository contracts
> current indexed evidence
> GPT-K/reference material
> memory/history
```

Historical material can explain prior decisions; it must not silently override current source or runtime observations.

## Governance discovery

For agents looking for applicable rules, documentation, enforcement ownership, and legitimate solutions to recoverable blockers, use [Governance and Rule Discovery](docs/GOVERNANCE_RULE_ROUTING.md). Identify the current workspace policy before classifying a blocker; resolve authorized prerequisites and continue. An explicit DENY remains binding until a proper authorization changes it.

## Execution boundaries

New workspace registrations default to read only. The local interpreter's
absolute path with `--version` is the only direct command probe under that
permission. Use the inspection and search tools for file reads.
Select **Allow local commands and writes** only for trusted workspaces and
clients. This grants local process execution under the server account.
The working directory is not a sandbox. LBE records decisions in the workspace
journal. Shell wrappers and recognized dangerous commands are denied.

`workspace_run` and `workspace_run_sequence` are the normal governed execution surfaces. They accept only registered workspace roots; add a directory in Control Center > Configuration before using it.

A separate **opt-in system-access tunnel** is being developed for operations that genuinely need to cross configured workspace boundaries. It is fail-closed and user-controlled. The user-facing contract is:

```text
birdeye access open
birdeye access status
birdeye access close
```

Do not infer that the system executor is complete merely because the access-state CLI works. See [Current status](docs/CURRENT_STATUS.md).

## Evidence language

Use explicit evidence classifications instead of treating a passing check as proof of a feature:

- **RUNTIME_PROVEN** — behavior observed through the relevant runtime surface.
- **PROVEN** — directly established by authoritative evidence.
- **IMPLEMENTED** — source exists, but runtime behavior may still need proof.
- **DOCUMENTED** — contract/design is written, not necessarily implemented.
- **INFERRED** — indirect conclusion requiring stronger proof.
- **UNVERIFIED** — required evidence has not been obtained.
- **STALE** — evidence no longer represents current state.
- **BLOCKED** — verification cannot proceed until a stated blocker is resolved.

A green test, file presence, registration, or wiring alone does not prove end-to-end behavior.

## Repository

Canonical GitHub repository: `Letterblack0306/Letterblack_BirdEye`. Repository source is authoritative for committed implementation. Local databases, leases, logs, and generated evidence are machine state and should not be committed merely to make the repository describe a live machine.

## Browser capability discovery for agents
6. [Browser capability and agent recovery](docs/browser-tools.md) - discover browser_action through live MCP tools/list; inspect relay health and extension heartbeat before declaring browser unavailable. A missing connector tool or external execution block is not a BirdEye denial. Reconcile uncertain request_id results; do not disable safeguards or duplicate the relay.

## Task acceptance for governed workspace commands

For local `workspace_run` and `workspace_run_sequence`, the command result
describes the process and Git observation. Read `requirement_evaluation` for
task acceptance. A successful operation can have a failed task result.

Use the existing `ledger_record` tool with the exact registered workspace ID,
a task ID, title and unique requirement IDs. This example shows the supported
criteria for two file changes. Replace the placeholders with actual values.

```json
{
  "requirements": ["report", "index"],
  "evidence": {
    "acceptance": {
      "root": "<resolved absolute workspace path>",
      "source_revision": "<full current Git HEAD>",
      "artifacts": {
        "report": {"path": "out/report.txt", "sha256": "<lowercase SHA-256>"},
        "index": {"path": "out/index.txt", "sha256": "<lowercase SHA-256>"}
      }
    }
  }
}
```

### Approval and evidence

The owner must review the task, requirements, root, source revision and expected
effects. Verify the event payload digest by hashing UTF-8 JSON serialized with
Python's `json.dumps(payload, sort_keys=True, ensure_ascii=False)`. The owner
signs the ASCII bytes of the following JSON array with Ed25519, using compact
separators and replacing the two placeholders with the event's exact values.

```json
["BirdEye/task-approval/v1","<event_id>","<payload_sha256>"]
```

Put the detached signature in hex under the task ID in
`config/governance.json` → `task_owner_signatures`. A new event requires new
approval even if its payload is identical. A digest alone cannot authorize it.
Keep the private key outside BirdEye and the executing account. The verifier
uses Python cryptography. An administrator independent of the execution account
must provision the raw 32-byte public key in the 64-bit Windows machine key
`HKLM\SOFTWARE\BirdEye` as binary value `TaskOwnerEd25519`, or in the
root-controlled file `/etc/birdeye/task-owner.ed25519` on Unix. Protect the
verifier, trust anchor and their parent paths from the evaluated process.
Never substitute a key supplied by the caller. A missing trust anchor or a
failed signature check produces NOT WORKING for task acceptance.

Supply the task ID when executing. An optional requirement ID must belong to
the contract. All requirements are evaluated for that execution. Each artifact
uses a relative path with forward slashes. The supported probes are a fresh
SHA-256 change and a fresh removal (`{"path":"out/old.txt","absent":true}`).
Use Git-visible regular files up to 1,000,000 bytes and stable HEAD. A failed,
missing, stale, unsupported or unsafe check prevents WORKING. Command and Git
diagnostics retain their native evidence labels separately.

### Recovery and receipts

A sequence step can declare `depends_on` with earlier step IDs. Use an empty
array only for an independently authorized step. An unmet dependency defers
its consumers. When omitted, the existing stop_on_failure setting controls
implicit sequencing. Each scheduled command still crosses the same LBE gate.
Review incomplete_operations and the original execution history. Reconcile
effects before retrying. Preserve the task ID and signed contract, use a fresh
attempt key after an authorized correction and rerun the fixed checks and
their affected neighbors. Replaying a prior request cannot grant fresh success.

The receipt stores the actual requirement results. The operation verdict
WORKING means every mandatory effect was observed for this execution. Formal
closure still needs the separate independent completion authority. A failed
or incomplete requirement is NOT WORKING. Only an independently evidenced
external prerequisite can justify BLOCKED for its operation. Continue
independent work and recheck the prerequisite. Neither condition ends the task.
