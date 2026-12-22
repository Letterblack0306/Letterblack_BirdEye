# BirdEye architecture contract

**Current authority (2026-12-18):** Oracle owns the canonical BirdEye service and source; MAIN and MINI are independent execution endpoints. The agent owns reasoning and decisions. No MINI dependency is required for Oracle or MAIN operation. The historical stabilization stages below are development evidence, not universal runtime gates.

## Runtime and ownership

Oracle (`/srv/Birdeye_MCP/current`, SMB share `\\10.78.0.1\Birdeye_MCP\current`) owns
the canonical BirdEye implementation and runtime. Follow the [startup procedure](../README.md#connect-and-operate).

- http_mcp_server.py serves loopback MCP and Control Center. source/mcp/mcp_server.py owns tool dispatch.
- source/control/ and ui/control_modules/ implement the UI and registry. config/config.json stores local choices. Registered commands follow actual workspace policy; ordinary authorized local absolute-path operations may also use the existing workspace bridge where its policy permits. Registration and indexing are not universal execution prerequisites.
- agent.py, the watcher and EYES own local indexing and retrieval. Memory is historical evidence. Skills are curated guidance. Neither grants execution rights.
- BirdEye, original LBE, and Brew are independently owned products. BirdEye's LBE-derived inspection and governance code is packaged and owned within BirdEye; no separate LBE or Brew service is a runtime dependency. The `lbe` inspection tool is optional for agents. `workspace_bridge.py` enforces BirdEye's configured workspace policy and preserves execution evidence; an application-level decision does not isolate the OS.
- tests/ covers BirdEye. The embedded LBE package has a separate suite. Keep historical recovery material outside discovery, indexing and launch paths.

## Acceptance

Verify registration, scoped indexing, retrieval, Skills, Memory, UI, LBE decisions,
execution effects, receipts and restart persistence. Record failures in
[local status](LOCAL_COMPLETION_STATUS.md). Freeze only a verified revision.

## Historical full architecture target and staged completion

This target supplements the local stabilization contract above. It is based on
the user's supplied excerpts from the original Implementation Assessment
(records 42, 164 and 167), plus the recovered planning documents
[01 — LBE governance](../Plan/01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md),
[02 — BirdEye tool architecture](../Plan/02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md),
and [BirdEye implementation plan](../Plan/BIRDEYE_IMPLEMENTATION.md). The complete
historical Implementation Assessment Markdown was not available for direct
comparison. These planning documents record Stages 0A/0B as partial and Stage
0C as blocked; they are not runtime evidence or authorization to execute.
The existing runtime is not accepted as complete against this broader target
merely because local tools or tests work.

**Owner correction — 2026-12-20:** The current recovery instruction authorizes
evidence-led implementation in the canonical Oracle workspace. The older Stage
0C “blocked” label remains historical evidence, not a present execution gate.
Historical retrieval is owned by the existing Project Memory and agent-session,
intent, test-report and receipt mechanisms. GPT-Knowledge and its projection are
retired; retain old host references only as provenance. Do not create a
replacement knowledge repository or enable excluded EYES domains to compensate
for repository-root documents that remain directly inspectable.

The following historical development sequence describes the earlier local-stabilization plan. Oracle is now the canonical deployed provider. Historical stage status is not an authorization decision or a reason to stop otherwise authorized work. Current scope and deployment are governed by owner decisions, actual policy and independently verified evidence.

The required sequence is:

1. **Stage 0A — Architecture and governance:** establish component ownership,
   authorization boundaries and existing dependencies.
2. **Stage 0B — Tool architecture:** recover and map existing implementations,
   owners, dependencies, permissions, availability and failure behavior.
3. **Stage 0C — Enforcement and isolation:** verify BirdEye's actual
   authorization boundaries and filesystem, process, network and credential
   isolation. Do not treat a separate LBE/A1 service or inspection preflight as
   a prerequisite.
4. **Local implementation:** complete BirdEye core, adapters, project/system
   registration, EYES, Memory, Skills, workspace intelligence and historical
   retrieval through the existing Project Memory, agent-session, intent,
   test-report and execution-receipt mechanisms. GPT-Knowledge is retired and
   is not an operational source or dependency.
5. **Automated acceptance:** verify functional behavior, integration,
   portability, isolation, recovery and regression against the full target.
6. **Oracle readiness:** assess deployment only after local acceptance.

### Ownership and authorization boundaries

- BirdEye owns capability intelligence: system and project registration,
  capability registration and discovery, EYES integration, retrieval,
  dependency resolution and machine-aware routing.
- BirdEye enforces its active policy and authorization boundaries on BirdEye
  execution surfaces. Tool availability, workspace registration, and an
  inspection result do not grant permission. Browser Relay, the Image
  Generation Engine, Brew, and original LBE retain independent ownership;
  none is a mandatory BirdEye runtime dependency.
- BirdEye may expose reused LBE-derived inspection and evidence capabilities as
  native tools. Agents select them when useful; they do not determine the
  user's objective, select every tool, control the workflow, or establish task
  success.
- System registration, project registration, capability registration, MCP
  authentication and task authorization are distinct. Registration or
  authentication in one category must not imply authority in another.
- Extend the existing canonical owners. Do not introduce competing controllers,
  registries, planners or persistence authorities.

The original target assigns Oracle ownership of the canonical cross-machine
EYES projection. The current local runtime owns an observation ledger and local
query projection. The [EYES replay contract](EYES_REPLAY_PROJECTION_CONTRACT.md)
now distinguishes those local mechanics from the Oracle projection target;
receiver, acknowledgement, deduplication and fold semantics remain unverified
and must be reconciled before implementation. Do not silently treat a local
projection as the accepted cross-machine authority.

### Current implementation status

This section defines the target, not a claim that the target is implemented.
Current evidence identifies an existing SSH transport for selected tools, but
not a canonical project-to-system ownership link or a complete capability
registration model. BirdEye workspace authorization has been exercised on one
execution surface; authorization and isolation across every side-effecting
surface remain unproven. See [the reconciliation record](ORIGINAL_PLAN_RECONCILIATION.md)
and [local completion evidence](LOCAL_COMPLETION_STATUS.md) for dated
findings and limitations.

## Historical staged completion status after dispatch implementation — 2026-12-15T14:01:55+04:00

This supplements the target above without rewriting it.

Stage 0A and 0B are now evidenced rather than asserted:
[execution route map](EXECUTION_ROUTE_MAP.md) lists every execution route
with file and line, its owner, and whether the embedded LBE clone authorizes it.

Stage 0C was not blocked. It was labelled blocked without a prerequisite. The
prerequisites are now explicit: B1 a process-lifetime orchestrator for approval of
escalations, B2 registry coverage for `desktop_action`, `image_generate`,
`image_deliver`, Browser Relay and remote/SSH, B3 an owner decision between the
arbitrary-argv policy and the clone's registered-catalog model, B4 a machine owner
on each root.

Implemented: `workspace_run`, `workspace_run_sequence` and the diagnostic bridge
now dispatch through `GovernedToolOrchestrator` with a receipt per operation, and
a denied request cannot reach a process. Proven live on `LETTERBLACK` with
allow, deny, escalate and two-step sequence receipts; full suite 200 passed.
"Oracle owns the canonical projection" is retained as a deferred requirement, and
the recovered `oracle_index_sync.py` is present for reconciliation but is not
accepted or wired.


## Investigation reconciliation — 2026-12-20

Owner authority: Oracle canonical provider; MAIN and MINI independent execution endpoints with machine-local dependencies and mutable state. BirdEye, standalone LBE and Brew remain independent. Embedded LBE inspection is optional; regular BirdEye policy governs execution; agent owns reasoning and recovery. Registration/indexing is not a universal prerequisite. Preserve existing Command Runner, EYES canonical projection, ledger and receipt mechanisms. Shared source does not authorize shared SQLite WAL state. Historical local-only statements are superseded where conflicting. Original plan remains historical authority: ../Plan/02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md. Project Memory records 46fcad83ca34ddc93ec0ba1538c9737c138af12e72e074ca7765228ef46c8d59 (original), e1a7e1af7e97d15017700f522b63f56ac9cac06aa919b82a94ba78c8fe772f57 (Dec 16), 12a2da8a7177e58b387f5e7fcca3fccd70448ebe623b7b041e333094ea6b4bf4 (Dec 18 entry), 1358c023e1b229776c40cc2aaf892038cf8237a60c4aa649f12e1a7af888e3b3 (reconciliation) establish intent, not runtime proof.

Source ownership: http_mcp_server.py transport; source/mcp/mcp_server.py dispatch; source/workspace/workspace_bridge.py execution; source/adapters/machine_ssh_target.py remote routing; source/core/project_ledger.py lifecycle; source/evidence/execution_evidence.py receipts; lbe_system/integration.py embedded inspection; agent.py and source/indexing/ EYES; source/control/control_center_api.py registry synchronization. Domain EYES config can override/fallback to main config; derived indexes are not canonical source. Integration adapters have distinct paths; reconcile policy rather than assume uniform dispatch. Preserve LoopTool migration exclusion. No duplicate controller, receipt resolver, knowledge store, mount or service justified.
