# Original plan reconciliation

Reconciles the original BirdEye design recovered from Project Memory
(Implementation Assessment records 42, 164, 167) against the code at
`bedfb68` on MAIN. Statuses are evidence labels, not approvals.

Status vocabulary: `IMPLEMENTED` code exists and a live behaviour was observed;
`PARTIAL` code exists but a stated responsibility is missing or narrowed;
`ABSENT` no implementation found; `DEFERRED` deliberately out of the current
phase. Nothing here authorizes a rebuild.

## R1 System registration, machine identity, dynamic connectivity

`PARTIAL`. `machine_ssh_target.py`, `remote_transport.py`, `workspace_identity.py`
exist, and `config.json` carries an `ssh_targets` list with `host`, `port`,
`user`, `expected_hostname`, `identity_file`, `default_workspace`. Connectivity is
an expectation-checked SSH target, with
`tools/local-mini-remote-control/` and `tools/oracle-gateway/maintain-reverse-tunnel.ps1`
maintaining it.

Gap: a machine is registered only as a connection. A registered project root
carries no owning machine, so the system-to-path relationship is not represented
in data at all. `roots` records are `{id, path, class, enabled, index, hash, git,
permission}`.

## R2 Project registration with user-controlled indexing boundaries

`IMPLEMENTED`. `config.json` `roots` with `class` in
workspace/reference/knowledge/memory/data, per-root `permission`
(`read_only` | `write_allowed`), `exclusions`, and `index`. Registration runs
through `/control/api/registry` with loopback client check, same-origin check and
revision compare-and-swap, and is audited to `state/config_changes.jsonl`.
Observed live: register, inspect and remove a disposable root, each returning 200
and leaving `roots: []`.

The owner chooses boundaries explicitly; nothing auto-registers by drive scan.

## R3 EYES indexing for workspaces, Memory and Skills

`PARTIAL`. `eye_database.py` (file events, hashing, `sync_all`) and
`eye_query.py` (workspace and vector query projections) implement EYES, with
three named domains. Live `birdeye_status` reported workspace
`CURRENT` with generation lag zero and `authority: local`, while memory and skills
reported `UNCONFIGURED` with reason "No active local root is configured".

Gap: memory and skills domains are only exercised when the owner registers those
roots, which the owner has not done. Domain code existing is not the same as those
domains having been accepted.

## R4 Knowledge retrieval and historical context

`IMPLEMENTED` locally, with the historical carve-out intact.
`knowledge_read`, `knowledge_route`, `memory_recall`, `memory_search`,
`memory_timeline`, `memory_conversation`, `memory_message`, `memory_related`,
`memory_sources`. Historical recall reports provenance and is read-only.
Live: `memory_recall` returned `Memory is not configured`; the skills catalog
returned `total: 0`. Both are truthful empty states, not failures.

## R5 Capability discovery, dependency resolution, machine-aware routing

`PARTIAL`, and the routing third is the real gap.
Discovery exists: 51 registered MCP tools with JSON schemas, plus the Agent Skills
catalog with `catalog`/`query`/`resolve`/`fetch_locked`/`resource`/`complete_task`
and task-scoped SHA-256 locks.
Dependency resolution exists only inside that skill model.
Machine-aware routing is `ABSENT`: `workspace_run` resolves a workspace against
the local registry and rejects anything else, as observed live with the message
"Unknown or unregistered workspace ... Registered workspaces: acc-fixture". There
is no path from a workspace to an owning machine and then to a remote owner.

Under the original design this is the central missing capability.

## R6 LBE / A1 as sole authorization authority

`PARTIAL`, with enforcement proven for one surface. `lbe_system/` and
`governance.json` gate `workspace_run`. Observed live: an allowed command ran with
exit 0; a blocked shell was refused with `LBE DENY: Operation is explicitly
forbidden by active policy.`, and no alternative route was found.
`lbe_status` reported the historical memory archive read-only with 16 memory
records and 83,670 indexed file records.

Not proven as *sole* authority: only the workspace execution surface was
exercised. Browser Relay, the image engine, desktop control and delivery tools were
not shown to pass through the same gate, so "sole" remains unverified.

## R7 Independent ownership of Brew, Browser Relay, Image Engine

`PARTIAL`. Browser Relay: `browser_relay/`, `browser_mcp.py`, `browser_tool.py`.
Image Generation Engine: `image_generation.py`, `image_delivery.py`. Both are
separate modules, not folded into a merged product.
Brew: `ABSENT` from this repository. `docs/SHARED_EVALUATION_CONTRACT.md`
describes Brew as retaining its own single-reasoning-agent architecture and its own
test, readiness and release process, so it is independently owned elsewhere rather
than missing by accident. No Brew module, directory or reference exists in the
tree that would let BirdEye call into it.

## R8 Execution, recovery, verification, receipts, continuity

`IMPLEMENTED` in outline. `workspace_run` and `workspace_run_sequence` with
`idempotency_key`, replay protection, and capability context; `execution_evidence.py`
writing hashed receipts under `state/executions/`; `revision_status`,
`workspace_command_history`, and `project_ledger.py` with
`state/project_ledger.sqlite3` and an append-only `project_ledger.jsonl`.
Root records expose `last_run_status`, `last_completed_at`, `last_error` and
`recovered_after_failure`, which is the continuity signal.
Not exercised this phase: interrupted-operation reconciliation and restart
continuity of an in-flight task.

## R9 Automated integration, regression and release acceptance

`PARTIAL`. 200 tests pass; `tools/reload_birdeye_http.py` performs a controlled
reload and then runs a real MCP acceptance pass; `tools/smoke_birdeye_http.py`
reports `BIRDEYE_HTTP_SMOKE=PASS`. `tests/conftest.py` and `pytest.ini` scope
discovery to `tests/`.
No CI workflow was found, so the suite is run by an operator, not enforced by the
repository.

## R10 The five responsibilities must not imply one another

`PARTIAL`. Four are genuinely separate today: machine registration (`ssh_targets`),
project registration (`roots`), MCP authentication
(`BIRDEYE_HTTP_TOKEN` bearer or loopback-only, decided in `http_mcp_server.py`),
and task authorization (`governance.json` + LBE). Registering a project grants no
execution authority, which matches the original intent.

Two weaknesses against the original rule:
Capability registration has no distinct owner. Capabilities are implied by the
tool schemas and the skills catalog, so there is nothing to register, inspect or
revoke separately.
Machine identity and project registration are not linked, so a project cannot be
expressed as "this path on that system", and machine registration currently
implies nothing about where paths live.

## R11 Oracle owns the canonical EYES projection

`NOT IMPLEMENTED`, and this is the clearest divergence from the original design.
The only Oracle artefact is `tools/oracle-gateway/maintain-reverse-tunnel.ps1`.
`oracle_index_sync.py` was already deleted in the working tree before this phase
and that deletion was **committed in `e0dd97f`**, so the repository no longer
contains the Oracle-side index sync that the original plan relied on. EYES now
declares `authority: local` with `local_projection_enabled: true`.

This does not break local operation, and it is consistent with the current
local-first decision to defer Oracle. It is not consistent with "Oracle owns the
canonical EYES projection", because the ownership was not deferred, it was
removed. Reconciling the two requires an explicit decision: restore the sync path
as a deferred capability, or record that local authority is now canonical by
design.

## Summary

| Requirement | Status |
|---|---|
| R1 System registration, machine identity, connectivity | PARTIAL (no machine on a path) |
| R2 Project registration with user boundaries | IMPLEMENTED |
| R3 EYES for workspaces, Memory, Skills | PARTIAL (memory/skills unconfigured) |
| R4 Knowledge retrieval, historical context | IMPLEMENTED |
| R5 Capability discovery, dependency resolution, machine routing | PARTIAL (routing ABSENT) |
| R6 LBE/A1 sole authorization | PARTIAL (one surface proven) |
| R7 Independent Brew, Browser Relay, Image Engine | PARTIAL (Brew ABSENT) |
| R8 Execution, recovery, receipts, continuity | IMPLEMENTED, recovery unexercised |
| R9 Automated integration and release acceptance | PARTIAL (no CI) |
| R10 Five separable responsibilities | PARTIAL (capability + machine/path) |
| R11 Oracle canonical EYES projection | NOT IMPLEMENTED (removed, not deferred) |

The two findings that matter most for planning: machine-aware routing is absent,
which is the capability the original design was built around, and the Oracle
projection ownership was deleted rather than deferred, which turns a planned phase
into a decision that has to be made.
