# Letterblack BirdEye

BirdEye is Letterblack's local evidence and workspace gateway for agents. It gives clients one bounded interface for discovering configured workspaces, inspecting current indexed state, retrieving historical context, resolving skills/knowledge, and performing governed workspace-scoped execution.

BirdEye runs locally. Its source-root registry starts empty: add only the directories you choose in Control Center > Configuration. Configuration changes persist in BirdEye's local configuration; registering a path does not move or modify its source files.

BirdEye is **not** the reasoning agent and its memory is **not** authoritative truth. The calling agent owns reasoning. BirdEye supplies evidence, capabilities, policy boundaries, execution surfaces, and receipts.

## Start here

Open `G:\Shared_server_Main\BirdEye` on MAIN. Z is the same checkout.
Read the [architecture contract](ARCHITECTURE_CONTRACT.md) and [local status](docs/LOCAL_COMPLETION_STATUS.md).
From the repository root, use VS Code **BirdEye on MAIN** or its equivalent
PowerShell command below. Skip startup if the server is already running.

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
