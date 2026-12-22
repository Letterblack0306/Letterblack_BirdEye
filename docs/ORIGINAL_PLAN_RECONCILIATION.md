# Original plan reconciliation

## Current architecture addendum — 2026-12-18

The December 13 standing architectural decision cited from Project Memory
(record `2ad50b892a459b8cafc87447fb72c17027a8396ca06d7553be4fce53948ed9b1`)
supersedes the older interpretation that BirdEye must use original LBE as a
universal execution controller. BirdEye, LBE, and Brew are independent
products. Reused LBE-derived features are BirdEye-owned native capabilities;
agents select them as tools when useful. Neither original LBE nor Brew is a
mandatory BirdEye runtime service, and no cross-product controller is required.

For BirdEye, the agent owns objective interpretation, capability selection,
execution sequencing, and evaluation of observed effects. BirdEye enforces its
actual configured workspace policy and genuine authorization boundaries.
Registration defines workspace scope, not blanket permission. LBE inspection,
preflight, task registration, and receipts are not universal execution
prerequisites or task-success proof. Ledgers and receipts remain useful for
accountability and explicit acceptance contracts.

**Applicability of historical gates:** the original Stage 0A–0C and later stage
gates described below concern BirdEye's own redevelopment, isolation and migration
at that historical phase. They are not universal prerequisites for routine
authorized work in an already operating BirdEye deployment. Apply current policy
and the actual task's acceptance conditions. Do not infer a DENY from a historical
unverified status or use an old plan to block independent authorized recovery.
Preserve actual security and release boundaries. The December 18 owner protocol
(record `12a2da8a7177e58b387f5e7fcca3fccd70448ebe623b7b041e333094ea6b4bf4`)
is the applicable agent-entry and continuation direction.

This addendum corrects the architectural interpretation; it does not claim
every BirdEye execution route has been independently runtime-verified. The
historical R1–R11 findings below remain evidence snapshots, not current
architecture requirements. Reconcile implementation claims against current
source and runtime behavior.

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

## Sequencing and current-state addendum — 2026-12-15T13:39:45+04:00

Source: user-provided excerpts from the Implementation Assessment (records 42,
164 and 167), the user's clarified implementation sequence, and three recovered
planning documents in the checkout. The complete historical Implementation
Assessment Markdown was not available for direct comparison. This addendum
updates only conclusions affected by the supplied sequence, recovered plans and
current checkout; the R1–R11 assessment above remains a historical snapshot
against `bedfb68`.

**Owner correction — 2026-12-20:** The user's current recovery instruction
supersedes the older Stage 0C source-execution hold for the authorized Oracle
workspace. That historical hold is not a present execution prerequisite.
GPT-Knowledge is retired and must not be used as a retrieval source, fallback,
registry or runtime dependency. Preserve the old host and plan references below
as provenance only; do not replace that route with another historical knowledge
repository.

The recovered [01 governance plan](../Plan/01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md),
[02 tool-architecture plan](../Plan/02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md)
and [implementation plan](../Plan/BIRDEYE_IMPLEMENTATION.md) are planning
artifacts. Their Stage 0A/0B/0C labels and older Test-only source-edit boundary
are historical planning state, not current execution gates. The 2026-12-20
owner instruction authorizes evidence-led implementation in the canonical
Oracle repository root under live BirdEye governance. These documents do not
establish deployed behavior; current claims still require source, runtime and
independent verification.

### Required execution order

1. **Stage 0A — Architecture and governance:** establish ownership, authorization
   boundaries and existing dependencies.
2. **Stage 0B — Tool architecture:** recover and map existing implementations,
   owners, dependencies, permissions, availability and failure behavior.
3. **Stage 0C — Enforcement and isolation:** prove LBE/A1 authorization and
   filesystem, process, network and credential isolation.
4. **Local implementation:** complete BirdEye core, adapters, project/system
   registration, EYES, Memory, Skills, workspace intelligence and historical
   retrieval through existing Project Memory, agent-session, intent, test-report
   and execution-receipt mechanisms. GPT-Knowledge is retired.
5. **Automated acceptance:** verify functional behavior, integration, portability,
   isolation, recovery and regression against the full original contract.
6. **Oracle readiness:** consider deployment only after local acceptance.

Local-first is the controlled completion environment, not a decision to remove
Oracle's intended EYES responsibility. Oracle is not to be deployed before the
local gates pass.

### Ownership and independent responsibilities

- BirdEye owns its capability-intelligence product and its system, project and
  capability registration, EYES integration, retrieval, dependency resolution
  and machine-aware routing.
- LBE/A1 is the sole task-authorization authority. BirdEye, Browser Relay, the
  Image Generation Engine and Brew remain independently owned components; their
  independent ownership does not authorize bypassing LBE/A1.
- System registration, project registration, capability registration, MCP
  authentication and task authorization are distinct responsibilities. Evidence
  of one must not be used as evidence for another.
- Do not add a competing controller, registry, planner or persistence authority.
  Extend the existing canonical owner only after Stage 0A/0B maps its contract.

### Corrections against current checkout

- **R5 is partial, not wholly absent.** `machine_ssh_target.py` routes selected
  workspace tools over verified SSH through configured target aliases. The
  missing relation is a canonical registered project-to-system ownership link;
  transport alias routing alone does not provide project registration or
  general capability ownership. `remote_transport.py` is a separate
  lease-and-token TCP bridge to BirdEye stdio; it is not the SSH workspace
  router.
- **R6 remains partial.** `tests/test_workspace_run.py` exercises LBE decisions
  for workspace command execution and checks a blocked command has no marker
  effect. `workspace_bridge.py` explicitly notes that its path checks do not
  sandbox trusted code. The current evidence does not establish a common LBE/A1
  decision gate on every side-effecting tool, nor filesystem, network and
  credential isolation across all execution surfaces.
- **R10 remains partial.** `config.json` currently separates `roots` and
  `ssh_targets`; capability registration is not yet a distinct, established
  owner. MCP authentication is separately implemented by the HTTP transport.
  The project-to-machine link and independent authorization proof remain open.
- **R11 remains unresolved.** A recovered, untracked `oracle_index_sync.py` is
  present in the current worktree but is dormant and unverified. It reads a
  separate `sources.json` registry and writes EYES ledger rows directly, so it
  must not be activated or accepted as-is: both behaviors need reconciliation
  with canonical BirdEye registration and the EYES replay/projection contract.
  The local runtime still owns an observation ledger and local query
  projection; a dated addendum to `docs/EYES_REPLAY_PROJECTION_CONTRACT.md`
  now records Oracle as the target owner of the cross-machine canonical
  projection. Receiver, acknowledgement, deduplication and fold behavior
  remain unverified. At 2026-12-15T13:42:30+04:00, the local `config.json` and
  `eye_workspace.json` files had empty root lists, and the optional EYES Memory
  and Skills roots were null. The live service was not checked.
- The six-stage acceptance is **not complete**. Prior targeted test results in
  `docs/LOCAL_COMPLETION_STATUS.md` are dated evidence, not proof of current
  runtime health or complete Stage 0C isolation. The complete original assessment
  source remains unavailable, so reconciliation is limited to the supplied
  excerpts, recovered planning documents and existing repository evidence.

The next work is to reconcile Stage 0A/0B against the recovered plans, then
close Stage 0C only through its authorized isolation route. The recovered
implementation plan says no source execution or application testing until
clone parity, all-execution dispatch and isolation are accepted. Product
implementation and Oracle activation remain gated; no external service or
registry was changed for this addendum.

### Initial Stage 0B source-routing map — 2026-12-15T13:40:34+04:00

Static inspection only, against the current MAIN checkout. This is a bounded
dispatch map, not the complete per-tool contract required by the recovered
Stage 0B plan. Tool schemas and branches do not establish live availability,
caller permissions or accepted behavior.

| Surface/family | Current source and effect | Authorization evidence at dispatch | Remaining Stage 0B evidence |
|---|---|---|---|
| Project and connection registration | `control_center_api.py` updates the local `config.json` and atomically mirrors root records into the EYES domain JSON files; it audits changes to `state/config_changes.jsonl`. `add_connection` stores SSH connection fields and a default absolute workspace path. | Control Center checks loopback/token authorization, same-origin and configuration revision. These checks do not imply task authorization. | Separate the canonical project/system relationship from connection metadata. Current root records have no machine ID; `add_connection` does not attach a registered project to a system. Confirm the runtime and authorization behavior without mutating the owner-selected empty configuration. |
| Embedded LBE clone | [`lbe_system/source/pyproject.toml`](../lbe_system/source/pyproject.toml) exposes an `lbe` entry point to `product_entry.py`; the package includes `runtime/tool_orchestration.py` and the governed product CLI. The BirdEye adapter in [`lbe_system/integration.py`](../lbe_system/integration.py) exposes five read-only LBE tools. | [`workspace_bridge.py`](../workspace_bridge.py) directly imports the LBE mode controller and authorization resolver for workspace commands. Source inspection does not show BirdEye MCP dispatch through the clone's `GovernedToolOrchestrator` or prove full original-CLI feature parity. | Reconcile the complete original LBE CLI feature/tool inventory with this embedded source and trace every BirdEye execution through the existing clone lifecycle, without adding another guard or receipt system. Runtime behavior remains gated on Stage 0C. |
| Workspace command, sequence and identity | [`mcp_server.py`](../mcp_server.py), [`workspace_bridge.py`](../workspace_bridge.py), [`execution_evidence.py`](../execution_evidence.py); local commands, journal and receipts. | Local command execution calls the embedded LBE mode/authorization resolver. This does not prove complete LBE CLI clone parity. | Reconcile every caller, permissions, indirect routes, receipt lifecycle and permitted/denied effects. |
| Machine-qualified workspace tools | [`machine_ssh_target.py`](../machine_ssh_target.py) sends selected calls over verified SSH; target `mcp_server.invoke` handles the request. Unmatched targets stay local; matched transport failures return errors rather than local fallback. | Remote host identity is checked before invoking remote BirdEye; the remote process must still enforce the complete LBE clone. | `add_connection` validates/stores an absolute default workspace path, while `workspace_bridge.resolve_workspace` resolves registered workspace IDs. The SSH adapter forwards the stored path as `workspace`; this is a static compatibility concern for remote `workspace_run`, not a runtime finding. No targeted `machine_ssh_target` test was found under `tests/`. Verify routing and failure behavior only after Stage 0C. `ssh_targets` does not bind canonical project registrations to systems. |
| Browser and desktop | [`browser_mcp.py`](../browser_mcp.py) routes browser commands through `run_command` to the separate browser tool/relay. `desktop_action` similarly starts [`desktop_surface.py`](../desktop_surface.py) through `run_command`. Both supply the BirdEye source directory as the workspace. | Both use the workspace bridge's coarse `inspect`/`modify` gate if the request resolves. This is not evidence of action-, target-, or network-specific LBE authorization or OS isolation. | The bridge resolves configured workspace IDs, while these callers pass a path; with the current empty root configuration this is a static availability concern, not a reproduced failure. Verify exact browser/desktop target scope, all downstream effects, failure reconciliation and isolation only after Stage 0C. |
| EYES maintenance | `eyes_rebuild` calls the query projector directly. `eyes_retirement` has a separate evidence checklist and can write a retirement marker when its checks pass. | No common task-level LBE decision is visible at MCP dispatch. | Establish ownership against the original Oracle projection requirement and current replay contract; verify the gate and lifecycle only after Stage 0C. |
| Skills, ledger and shared-chat extraction | `skills` routes catalog, locking/relocking, promotion and task completion; ledger tools write the local task ledger; `chatgpt_share_extract` can fetch a public URL and optionally save content. | `requested_by`, idempotency keys and operation-specific checks are present but are not proof of an LBE/A1 authorization decision. | Map exact read/write operations, canonical storage owners, external network use, authorization and failure/partial-write behavior. |
| Image generation and delivery | [`image_generation.py`](../image_generation.py) can call configured external image providers; [`image_delivery.py`](../image_delivery.py) writes a destination file. | Direct MCP dispatch is visible; no shared LBE gate is evident there. | Confirm separately owned Image Generation Engine boundary, credential handling, path scope, permissions and verification behavior. |
| Linear and LLM integrations | [`linear_gateway.py`](../linear_gateway.py) reads through the configured Linear credential; writes require an owner policy and team match. LLM tools use the local managed-gateway adapter and may route prompts externally. | Provider-specific checks exist, but no common LBE/A1 decision is evident in the MCP dispatch. | Confirm endpoint/runtime availability, caller tiers, external side effects, secrets isolation and integration ownership; do not invoke. |
| Loop routing | [`loop_mcp_server.py`](../loop_mcp_server.py) and [`loop_registry.py`](../loop_registry.py) maintain `state/loops.json`; loop tools are added by the HTTP surface. | Loop state writes are dispatched directly, outside the workspace command gate. | Reconcile the current exposed route with the recovered plan's explicit exclusion of `loop_*` from migration; do not alter loop state or data. |
| Read-oriented discovery and retrieval | Search, inspect, status, knowledge, Memory and LBE evidence tools are routed to their existing modules. | Read-only behavior is described by schemas/contracts; no whole-surface runtime audit was performed. | Confirm source authority, data scope, freshness, privacy and actual per-client visibility without relying on schema alone. |

The map confirms why workspace-command tests cannot establish universal LBE/A1
enforcement. No runtime, browser, provider, service or boundary probe was run;
the current tool listing and per-caller exposure remain unverified.

The current source declares 46 base HTTP tools: 39 tool entries directly in
`mcp_server.py`, six imported Linear schemas and one imported browser schema.
The HTTP surface adds five `loop_*` tools, for 51 source-declared names; the
loop stdio server also declares two workspace tools that are not added as
separate HTTP names. This is a static count, not a current client listing.
Capability schemas are embedded/imported declarations, not an explicit
user-controlled capability-registration lifecycle. The recovered 02 plan's
37-base count is tied to its pinned historical revision and must not be used
as the current source count. `_MUTATION_TOOLS` selects idempotency/replay
handling; `_contract_invoke` does not itself make an LBE/A1 authorization
decision. A replay key or provider-specific policy is not task authorization.

## Correction: Stage 0C was not blocked, and workspace dispatch is now implemented — 2026-12-15T14:01:55+04:00

The entries above record Stage 0C as blocked and source implementation as gated on
it. That framing was wrong and is superseded here.

Stage 0C was never blocked by a technical restriction. It was labelled blocked
without a prerequisite. The actual prerequisites are four, and they are now
written down with the code that produces each one in
[the execution route map](EXECUTION_ROUTE_MAP.md): B1 no process-lifetime
orchestrator, B2 four execution surfaces outside any registry, B3 a real semantic
conflict between the owner's arbitrary-argv policy and the clone's intentional
registered-catalog model, B4 no machine owner on a root. Three of the four are
work items, not gates. Only B3 needs an owner decision.

Implementation performed, not just recorded:

- `workspace_bridge._authority_gate` is deleted, so BirdEye no longer holds a
  second authorization path. `_governed_execute` registers
  `workspace.inspect`/`workspace.modify` in the clone `ToolRegistry`, invokes
  `GovernedToolOrchestrator`, and runs the subprocess only inside an authorized
  tool handler.
- `workspace_run`, `workspace_run_sequence` (per step) and the diagnostic
  `execute` route all use it. `state/workspace_journal.jsonl` now records
  `receipt_id` for `LBE_ALLOW`, `LBE_ESCALATE` and `LBE_DENY`.

Live evidence on `LETTERBLACK`: allowed `git status --short` returned
`dispatch: governed-tool-orchestrator`, `tool_id: workspace.modify`,
`status: EXECUTED`, exit 0, with a receipt id; a blocked `powershell -Command
New-Item` returned `LBE DENY` with a receipt id and created no file; an
intent/scope conflict returned `LBE ESCALATE` with a receipt id; a two-step
sequence produced two distinct receipts. Full suite **200 passed**.

Consequence for the table above: rows for `workspace_run`,
`workspace_run_sequence` and the diagnostic bridge now have a common task-level
LBE decision at dispatch. `desktop_action`, `image_generate`, `image_deliver`,
Browser Relay, `loop_*`, Linear/LLM and ledger writes still dispatch directly, so
"sole authorization authority" remains unproven for those rows specifically.
