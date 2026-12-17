# BirdEye on MAIN

This is the authoritative architecture for local stabilization from 2026-12-15.
Git revision 47a9c7f preserves the earlier Oracle-only design. Cloud deployment
requires separate approval after local acceptance. No MINI dependency is required.

## Runtime and ownership

Oracle (`/srv/Birdeye_MCP/current`, SMB share `\\10.78.0.1\Birdeye_MCP\current`) owns
the canonical BirdEye implementation and runtime. Follow the [startup procedure](../README.md#start-here).

- http_mcp_server.py serves loopback MCP and Control Center. source/mcp/mcp_server.py owns tool dispatch.
- source/control/ and ui/control_modules/ implement the UI and registry. config/config.json stores local choices. Only explicitly enabled workspaces are eligible for commands.
- agent.py, the watcher and EYES own local indexing and retrieval. Memory is historical evidence. Skills are curated guidance. Neither grants execution rights.
- lbe_system/integration.py binds the embedded LBE package under lbe_system/source. source/workspace/workspace_bridge.py must obtain a decision before executing commands and preserve receipts. An audit decision does not isolate the OS.
- tests/ covers BirdEye. The embedded LBE package has a separate suite. Keep historical recovery material outside discovery, indexing and launch paths.

## Acceptance

Verify registration, scoped indexing, retrieval, Skills, Memory, UI, LBE decisions,
execution effects, receipts and restart persistence. Record failures in
[local status](LOCAL_COMPLETION_STATUS.md). Freeze only a verified revision.

## Full architecture target and staged completion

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

Local development is the controlled environment for completing the full
BirdEye architecture, not a reduced standalone product. Oracle readiness comes
only after local implementation and automated acceptance; no Oracle deployment
is authorized by this contract.

The required sequence is:

1. **Stage 0A — Architecture and governance:** establish component ownership,
   authorization boundaries and existing dependencies.
2. **Stage 0B — Tool architecture:** recover and map existing implementations,
   owners, dependencies, permissions, availability and failure behavior.
3. **Stage 0C — Enforcement and isolation:** verify LBE/A1 authorization and
   filesystem, process, network and credential isolation.
4. **Local implementation:** complete BirdEye core, adapters, project/system
   registration, EYES, Memory, Skills, GPT-Knowledge, connectivity and execution.
5. **Automated acceptance:** verify functional behavior, integration,
   portability, isolation, recovery and regression against the full target.
6. **Oracle readiness:** assess deployment only after local acceptance.

### Ownership and authorization boundaries

- BirdEye owns capability intelligence: system and project registration,
  capability registration and discovery, EYES integration, retrieval,
  dependency resolution and machine-aware routing.
- LBE/A1 is the sole authority for task authorization. Tool ownership by BirdEye,
  Browser Relay, the Image Generation Engine or Brew does not grant authorization
  to bypass LBE/A1; each remains independently owned and must retain that
  boundary.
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
registration model. LBE/A1 behavior has been exercised on workspace execution;
authorization and isolation across every side-effecting surface remain
unproven. See [the reconciliation record](ORIGINAL_PLAN_RECONCILIATION.md)
and [local completion evidence](LOCAL_COMPLETION_STATUS.md) for dated
findings and limitations.

## Staged completion status after dispatch implementation — 2026-12-15T14:01:55+04:00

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
