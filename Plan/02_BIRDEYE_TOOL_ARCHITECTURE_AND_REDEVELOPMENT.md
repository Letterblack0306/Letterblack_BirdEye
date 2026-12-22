# BirdEye Tool Architecture and Redevelopment Specification

**Stage 0B and subsequent implementation | 30 November 2026; owner direction updated 7 December 2026 | Status: canonical source inventory recovered read-only; deployment, exposure and execution gates pending**

> **Historical planning artifact:** Its BirdEye-as-master, complete LBE CLI
> clone, universal LBE authorization, mandatory preflight, and Test-only
> implementation requirements are superseded by the December 13 independent-
> products decision cited in [the current reconciliation](../docs/ORIGINAL_PLAN_RECONCILIATION.md).
> BirdEye owns its reused LBE-derived capabilities; agents choose relevant
> tools. Original LBE and Brew are not runtime dependencies. Follow the current
> [architecture contract](../docs/ARCHITECTURE_CONTRACT.md) and
> [governance routing](../docs/GOVERNANCE_RULE_ROUTING.md).

**Current owner correction — 2026-12-20:** This document remains a historical
source inventory, not the current operating contract. BirdEye, original LBE and
Brew are independent products; BirdEye agents own reasoning and capability
selection, and BirdEye governance owns applicable authorization and execution
accountability. The older universal-LBE-controller, mandatory Stage 0C and
Test-only restrictions are superseded for the current authorized Oracle
recovery. Historical decisions use the existing Project Memory service;
working history uses existing agent-session indexes/logs, intents, test reports
and execution receipts. GPT-Knowledge is retired and must not be used as a
retrieval source, fallback, registry or runtime dependency. The optional
knowledge_route/local_projects capabilities remain limited to their separate
user-configured local-root purpose; they are not substitutes for Project Memory
or session history. Absence of a configured local knowledge root does not block
historical retrieval or read-only workspace inspection.

## 1. Objective and dependency
Reconcile the complete BirdEye tool architecture with BirdEye as the master for task/workflow orchestration. BirdEye must contain the complete feature and tool set of the LBE CLI through its existing BirdEye-owned clone; LBE governance applies to all execution. A registered workspace ID supplies exact identity and scope for workspace-bound operations and intent-triggered indexing, but does not limit governance to registered paths or authorize scope expansion. All implementation changes must be made only to cloned BirdEye items in the designated Test workspace; do not modify the original LBE CLI or the separate PC indexer project. Do not introduce a separate guard, a new policy hook, or a partial recreation. The agent-facing LBE audit service remains a distinct workspace-audit interface; do not conflate it with the clone's execution or receipt lifecycle. Read [01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md](01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md) first. The final exposure count is an output of source/runtime reconciliation, not an arbitrary target.

The read-only source-to-Test placement inventory is in
[03_BIRDEYE_SOURCE_TO_TEST_CAPABILITY_MAP.md](03_BIRDEYE_SOURCE_TO_TEST_CAPABILITY_MAP.md).
It is a recovery map, not authorization to transfer or run source. The V2
Test workspace remains blocked until its Stage 0C enforcement and isolation
gates are independently verified.

**Migration scope decision (2026-12-06):** exclude all `loop_*` tools,
`loop_mcp_server.py`, `loop_registry.py`, and loop-routing state from the new
workspace. The loop references and counts below document historical source
composition only; they do not authorize migration or exposure. Do not remove
or alter the old source, archived records, or existing loop data.

**Owner clarification (7 December 2026):** BirdEye is to contain the complete
feature and tool set of the LBE CLI through its existing independent clone.
LBE governance applies to every execution. A registered workspace ID defines
the exact workspace scope used for workspace-bound operations and the
intent-to-index trigger; unmatched or ambiguous intent does not trigger
indexing, and no execution bypasses LBE governance. Make changes only to
cloned BirdEye items in Test, never to the original LBE CLI or the separate
PC indexer project. The agent-facing audit service remains distinct. This is
the confirmed target design, not proof of clone completeness or runtime
dispatch. This correction supersedes all earlier path-limited statements in
this document.

## 2. Architecture and ownership
Oracle is the central BirdEye service provider and canonical EYES projection owner. MAIN and MINI are independent consumers/local execution environments; they own their own applications, workspaces and machine configurations. Use existing adapters and dynamically resolved identities, paths, ports, endpoints and dependencies. No per-machine duplicate implementation where a shared interface suffices. Brew, browser and Image Generation Engine retain independent ownership. Preserve BirdEye's independent LBE clone with full LBE CLI feature/tool parity and govern every execution through it. Registered workspace identity bounds workspace operations and selects the intent-triggered indexing scope; it is not an exemption from governance for other execution. Preserve EYES, machine, task, and existing evidence owners through declared interfaces; do not create a parallel controller, planner, registry, or persistence system.

**Owner-provided connectivity evidence (2026-12-07):** the owner identifies
`10.77.0.2` as MAIN and `10.77.0.4` as MINI. A manually run SSH probe from
`birdeye-mcp` to MINI (`10.77.0.4`) succeeded using the fleet-key file and
returned the expected MINI host identity. An attempt from the same source to
MAIN (`10.77.0.2`) timed out on SSH port 22. These are point-in-time results
for those routes only; the timeout does not distinguish host availability
from routing, firewall, or SSH configuration. Neither result establishes
BirdEye agent authorization, LBE enforcement, isolation, reverse reachability,
or fleet-wide availability. They have not been independently reproduced.

**Live BirdEye source recovery (2026-12-07):** the mounted live source root is
available at `R:\home\ubuntu\birdeye-control`. Its README identifies the source
of truth as this live Oracle workspace, with `control.py` as the Oracle
coordinator and `Letterblack_BirdEye/` as the preserved development checkout.
Read-only provenance found the development checkout at revision
`c2d929ce8e2438a006576dab6d558ebfb3bdce07` with three untracked diagnostic
files. This source evidence is not a transfer authorization, deployment
identity, or proof of runtime parity. The mounted source may contain private
authentication files and runtime state; implementation staging must exclude
credentials, unrelated live databases, caches, logs, and retired state.
Private-key material was shared in the conversation and must be treated as
compromised and rotated before further use. The key, endpoint address, and
account name are intentionally omitted from this plan.

Workspace registration is project-based and user-controlled: a user explicitly
registers each individual project directory. Registration must not scan
drive contents, add parent/sibling roots, or rely on hardcoded workspace
paths. Indexing and inspection stay within the registered project scope and
the existing policy. Keep project-root registration distinct from MCP-server,
OAuth/client, machine, capability, and task-contract registration. Use the
existing registration owner and UI/API; do not create a second project
registry. The architecture and indexing PDFs identify `sources.json` as an
existing PC source-scope mechanism. The pinned BirdEye source includes a
reader for the configured source list, but the live registry schema, values,
and connection to the user-facing project-registration flow remain
unverified.

The later restoration documented in `Birdeye_architecture.pdf` says Oracle
is the sole BirdEye MCP provider and no Windows MCP service was installed.
Treat earlier Windows-hosted arrangements as historical; do not add another
gateway or machine-specific copy of a shared capability.

Separate internal primitives, shared services, adapters, agent-facing MCP interfaces and operator-facing maintenance. A capability may need multiple interfaces only when distinct contracts, risk or consumer needs justify them. Internal primitives are not automatically exposed to agents. Prefer composable narrow operations, not a universal unrestricted command interface.

## 3. Required capability relationship map
The following are families for inventory and design, not newly invented tool names or proof of existing implementation.

| Family | Responsibility | Shared dependency / boundary | Acceptance example |
|---|---|---|---|
| Discovery and routing | Resolve task-relevant capabilities, schema, versions and availability | Existing capability catalog, skills, LBE scope | Relevant callable set, unavailable reason, no ghost tools |
| Workspace identity and inspection | Resolve registered project/machine, inspect files and Git state | Filesystem adapter, registry, authorization | Correct root/revision, scope denial |
| Registration and storage | Explicit user registration of individual project roots, volumes, mount status, backup integrity | Existing registry, OS adapters | Only the selected project is in scope; no drive-wide scan, auto-registration, or hardcoded workspace path |
| Index ingestion and search | Incremental updates, checkpoints, journals, EYES query | Registered sources, hashing, canonical Oracle projection | Add/edit/delete/replay, dedup, freshness |
| Memory, skills and knowledge | Retrieve provenance-linked history, locked skills and canonical guidance | Existing EYES and source owners | Correct source authority, lock/tamper tests |
| Transport and auth | MCP, SSH, existing WireGuard, GPT Tunnel, endpoint resolution | Existing credentials/config, machine adapter | Identity, reconnect, independent failure, denial |
| Governed execution | Typed filesystem/terminal/application operations | LBE/A1, target machine runtime | Authorized effect plus receipt; denied effect absent |
| Git/build/test | Revision-aware development, dependency and build verification | Existing Git and execution adapters | Reproducible build, regression, no unapproved push |
| Runtime maintenance | Process, service, startup, task and orphan diagnostics | OS-specific adapters, owner scope | Correct ownership, restart/reattach, no duplicate processes |
| Verification and evidence | Observe actual effects, compare expected result, recovery | Existing evidence records and domain checks | Independent evidence; no false completion |
| Browser and external adapters | Invoke existing legitimate specialized capability | Existing provider ownership and permission | Correct target/session, failure reconciliation |

Map producer/consumer edges, shared data owners, dependencies, authorization points and failure propagation before finalizing each tool. Inventory physical implementations, internal methods, CLI, MCP and UI entry points separately. Identify overlapping effects even when names differ. Use committed schemas as the inventory basis; do not create another registry or duplicate catalog.

### 3.1 Evidence-backed inventory and per-component plan

The initial rows below distinguish recovered source from architecture
references. Their source-absence statements were written before the
canonical repository was located; the read-only source reconciliation in
§3.1.4 supersedes those statements where it provides newer evidence. Names
from PDFs and plans are not verified tool IDs unless confirmed in that
source reconciliation.

| Actual artifact or documented anchor | Current evidence and concrete gap | Boundary and exposure rule | Shared dependencies and ordered action |
|---|---|---|---|
| Separate PC indexer project (out of BirdEye scope) | Previously observed as a separate project; no further source review is in scope. | Not a BirdEye feature, clone item, or migration dependency. Do not reuse, modify, transfer, or expose it as BirdEye indexing. | Excluded by owner direction. Continue only with BirdEye-owned indexing capabilities and their existing owners/contracts. |
| Oracle batch receiver, acknowledgement, and EYES fold | No authoritative receiver/fold implementation was recovered in the authorized source review. The README describes Oracle as sole folder of acknowledged batches; client behavior cannot prove this server contract. | Oracle owns canonical projection writes. Internal service only; do not expose storage/fold operations directly to agents or PC consumers. | Depends on batch schema, authentication, durable receipt, deduplication, checkpoint semantics, and EYES projection owner. Recover source and tests before client redesign. |
| BirdEye workspace registration and indexing scope | Workspace registration remains user-controlled through the existing BirdEye registry. Applicable governed project work records intent through the existing BirdEye ledger; read-only discovery does not require manual job registration. | The earlier LBE-triggered cross-machine indexing description is historical and does not make LBE a BirdEye controller or prerequisite. Do not auto-register, scan drives, expand parent/sibling roots or add another registry. | Reconcile the existing BirdEye workspace, intent and EYES source owners; correlate machine/workspace/intent only where evidence establishes them. Keep indexing and read-only inspection distinct. |
| `eye.py` | Canonical source recovered at the pinned commit. It combines `eye_workspace.json`, `eye_memory.json`, and `eye_skills.json`; it also reads enabled remote source records from a fixed shared-indexing location and builds remote roots. Live source-list values and registration UI/API are not in the reviewed source slice. | Root/configuration owner, not a new project registry. Preserve individual user registration; no drive-wide scan or path expansion. The fixed `/home/ubuntu/birdeye-control/indexing` path is a portability/configuration defect to resolve only after authorization. | Reconcile with `config.json`, the actual `sources.json` schema, machine identity, EYES and the existing user-facing registration path. Do not copy production registrations. |
| `oracle_index_sync.py` | Canonical source recovered at the pinned commit; `eye.py` reads the configured shared `sources.json` path and builds remote roots from enabled records. The receiver/fold and live registry are still unverified. | Oracle-internal ingestion only; never expose storage/fold operations to general agents or add a competing sync queue. | Reconcile `inspect`, `manifest`, `apply`, and `finalize` with the receiver, acknowledgements, checkpoints, EYES fold and explicit project registration before any change. |
| `agent.py` | Canonical source recovered at the pinned commit; imported by `mcp_server.py` for workspace context, search, inspection and database status. Exact live caller coverage is unverified. | Existing internal/shared implementation; expose through named MCP contracts and route all execution through the BirdEye LBE clone. | Compare callers and shared roots with `mcp_server.py`, `eye.py`, `eye_database.py` and `workspace_identity.py`; do not duplicate indexing or authorization. |
| `mcp_server.py` | Canonical source recovered at the pinned commit; it defines base MCP schemas and dispatch. Schemas are embedded in Python and imported adapters; no separate root `source-tool-catalog.json` was found. | Source declaration is not deployment or permission evidence. Reconcile all execution routes through the complete BirdEye LBE clone; registered workspace identity determines workspace scope, not whether governance applies. | Reconcile the pinned source with the Oracle deployment, actual per-client `tools/list`, clone dispatch, and operation receipts. Do not create a replacement catalog or controller. |
| `memory_src/memory/model.py` | Documented canonical Memory representation; source and schema are not recovered. The pinned MCP source imports `memory.api` from `BIRDEYE_MEMORY_ROOT` (default `C:\MCP Local\Memory`), but that installation root is absent. | The LBE repository contains a separate project-scoped SQLite session/workspace memory implementation; it is not the external BirdEye Memory service or its API. Retrieval must preserve source authority and user/machine scope. | Reuse existing EYES Memory ownership, source lineage, and shared retrieval. Recover the external API/model, storage owner, and callers before adding fields or APIs. |
| `cloud-data-manifest.json` | Not found in the pinned repository root or declared Test sources. No signing or owner contract was found in the reviewed source. | Do not create it or treat the name in historical material as an active data owner. | Confirm with the existing EYES/source owner whether this is still required; if not, retain as a superseded historical reference. |
| `source-tool-catalog.json` | Not found in the pinned repository root or declared Test sources. The pinned `mcp_server.py`, `browser_mcp.py`, `linear_gateway.py`, and `http_mcp_server.py` contain committed declarations; `loop_mcp_server.py` is historical source evidence only and is excluded from the new workspace. | Do not create a JSON catalog merely to mirror existing schemas. A source declaration does not authorize agent exposure. | Use retained source as the inventory basis; reconcile it with live listings, caller tiers, LBE/A1 policy, versions and invocation evidence. Do not migrate loop tools or their entrypoint. |
| `tests/test_root_registry.py` | Documented registry test; current test file and behavior are unverified. | Test-only; must use isolated fixtures and must not read or mutate operational roots. | Recover with the authoritative registry and existing test runner. Establish regression baseline after Stage 0C. |
| `birdseye_fleet_audit.py` snapshots | Two inspected copies were byte-identical fleet audit utilities; they are not the LBE/A1 adapter. | Do not expose or treat them as enforcement. No execution was performed. | Keep as audit evidence only unless ownership and callers establish a current supported role. Do not build a parallel audit controller. |
| Historical GPT-Knowledge MCP host investigation (retired; provenance only) | Earlier read-only source inspection recorded the wrapper, divergent sibling API and upstream repository. | This was a separate adjacent service, not BirdEye EYES or a BirdEye tool surface. Registry contents and credentials were not accessed; no current authorized session was established. | Preserve provenance only. Do not restore, invoke, register, or use as a retrieval fallback. |
| Historical GPT-Knowledge source-handler analysis (retired; provenance only) | Earlier upstream and local handler inspection. | The handlers exposed a separate knowledge/project API; deployment identity and OAuth relationships were unresolved. | No BirdEye operational dependency. Do not copy, run, adopt or replace the retired route. |
| Existing Cline execution/result interface dependency | `BIRDEYE_LBE_AUDIT_RECOVERY.md` names the owner-reported `O:\birdeye-control\birdeye-cline-task-result.md` as a recovery lead. The artifact and any current caller/interface schema have not been recovered or verified. | Preserve as an existing integration dependency, not a BirdEye tool identity or permission. Do not add a Cline runner, gateway, provider, or login flow. The UI skill's conditional Cline sign-in guidance is a separate concern and does not establish an execution API. | Recover the authorized interface owner, invocation and result schemas, identity/scope binding, dependencies, completion/error/timeout/cancel behavior, and evidence handoff. 0B documents the contract; exercise it only after 0C and through the existing boundary. |
| Installed `lbe-guard-inspector` 2.0.3 | Static source review found an in-process authorization resolver and registered-tool dispatcher; install metadata is a local-file URL without a VCS revision. Its provenance and active enforcement are unverified. | Candidate evidence only; not proof of the existing clone's active BirdEye dispatch or OS boundary. Do not run until the applicable execution boundary and isolation gates pass. | Retain only as provenance evidence; reconcile all-execution dispatch against the actual clone, without adding a second controller. |

#### Inventory closure snapshot

This is the complete inventory supported by the authorized source slices
reviewed so far, not a claim that every deployed BirdEye service has been
found. Runtime data contents, credentials, token values, production source
registrations, and unapproved roots were not read or copied.

| Inventory class | Recovered count / identity | Status and boundary |
|---|---|---|
| Separate PC indexer | Separate project; excluded from BirdEye feature inventory and migration by owner direction. |
| Indexing transfer state | Seven named shared-state directories: `acks/`, `checkpoints/`, `content/`, `incomplete/`, `locks/`, `results/`, and `status/`; source snapshots and registry files also exist | Names and metadata only. Contents are operational state and were not inspected. The directories are not callable tools. |
| Oracle receiver, acknowledgement and EYES fold | No implementation recovered | README documents these responsibilities; server code, schemas, tests, and live receipts remain unavailable. |
| Workspace/root registration and indexing APIs | Documented anchors: `eye.py`, `agent.py`, `oracle_index_sync.py`; production `machines.json` is registration metadata | Current implementations/callers are not recovered. No execution adapter is established by machine registration. |
| BirdEye MCP tools and catalog | Historical source evidence: the pinned canonical source declares 37 base MCP definitions. The standard HTTP source adds five `loop_*` tools; its cloud profile adds one internal `remote_index_ingest` tool. A separate loop stdio entrypoint lists 44 entries including duplicate `workspace_run` and `workspace_run_sequence` names (42 unique IDs). | Historical source-declared counts only; all `loop_*` tools and loop-specific entrypoints/state are excluded from the new workspace. Counts are not a live `tools/list` or exposure authorization. The 28 November PDF's 44/26/18 snapshot remains historical and is not reconciled to this source version or client. See §3.1.4 for source identities and schemas. |
| Memory, Skills and Knowledge owners | `mcp_server.py` and `agent.py` are recovered, including Memory/Skills/Knowledge call paths. The expected `C:\MCP Local\Memory` and `C:\MCP Local\Skills\curated` roots are absent on this PC; `G:\Dev\MCP\Memory` is also absent. The Letterblack Capability Ecosystem plugin has its own indexed skills but is not registered as BirdEye runtime. | The LBE project’s tracked SQLite memory is project/session-scoped and does not satisfy the external `memory.api` dependency. Installed package revision, live APIs, data ownership, skill lock behavior and per-client exposure remain unverified. |
| Machine registry and adapters | The pinned repository includes `machine_ssh_target.py`, `remote_transport.py`, and `workspace_identity.py`; local production `machines.json` values were not inspected. | Source exists, but Oracle/MAIN/MINI identities, active target configuration, reachability and actual remote receipts are not verified. |
| Fleet audit utility | Two byte-identical snapshots of one Python utility | Static inventory only; not an enforcement mechanism and not executed. |
| Historical adjacent GPT-Knowledge service (retired; provenance only) | Earlier host, sibling API and upstream handler inventory. | These were not BirdEye tools or proven dependencies. | Preserve historical evidence only; no operational routing or fallback. |
| LBE clone source candidate | One locally installed `lbe-guard-inspector` distribution candidate | Unverified provenance evidence only; not established as the existing clone's active BirdEye dispatch or OS sandbox. |
| Historical BirdEye MCP snapshot | The 28 November 2026 architecture-PDF report records 44 registered definitions; 26 advertised available and 18 unavailable. The pinned source at `47a9c7f0829af9639750dd9c2eec7fe933dd9631` has different source-level counts and exact IDs. | Historical documentary snapshot only. Do not treat either count as the current Oracle or client listing. Reconcile versions and caller tiers with LET-108 and runtime evidence; an unavailable definition is not automatically a defect. |
| Historical capability holds and exclusions | The historical report was previously read as placing the Browser Agent itself on hold on MAIN and MINI under LET-140. The user clarified on 1 December 2026 that only its relay was meant to be retired; the Browser Agent remains intended. The pinned BirdEye source contains `browser_mcp.py`/`browser_tool.py` adapters coupled to `browser_relay`; its 21 October acceptance note is historical. | The clarification supersedes the whole-agent hold interpretation. The active `Browser_Agent` marker was corrected on 1 December but remains a status marker, not runtime evidence. Keep the agent identity; do not restore the retired relay. Reconcile the existing agent implementation and a non-relay execution path only after authorization. |
| Control Center, browser, application, SSH/VPN and other machine adapters | The pinned source contains BirdEye's `browser_action` relay path, machine-SSH and Control Center components. A local Codex extension package was separately inspected and contains static Chrome-plugin/Playwright instructions; one VS Code `computer-use`/CUA interaction was observed in the session (see §3.1.2). Neither establishes BirdEye runtime state. | Keep the Browser Agent distinct from the relay slated for retirement, `browser_action`, Codex's Chrome-plugin path, and native CUA. Do not create a replacement agent or infer a usable route from source presence. Preserve owning-PC execution and explicit user-selected tab/session boundaries. |

**Current tool inventory: SOURCE-RECOVERED; Stage 0B remains open.** A
read-only review of the canonical repository and pinned `main` commit
establishes exact committed schemas and entrypoint composition, detailed in
§3.1.4. It does not establish current deployment identity, source/runtime
parity, per-client availability, authorization, or actual effects. The 28
November PDF's 44/26/18 count is a separate historical snapshot; the six
GPT-Knowledge names remain adjacent-service history, not BirdEye tools.

To close 0B, reconcile the pinned source with the deployed Oracle revision,
actual `tools/list` results for every authorized client and transport,
configured permission/caller tiers, source registry schema, tests, and
ownership decisions. Inventory the non-MCP Control Center, bridge, watcher,
and maintenance interfaces without converting them into new agent tools;
record exact registered, internal,
externally listed, conditional, denied, unavailable, and per-client counts.
Until that reconciliation is evidenced, keep the inventory source-backed but
explicitly incomplete and do not claim 0B complete.

The final per-tool record must identify the exact name/ID, owning server and
revision, input/output/error schema, responsibility and side effects,
dependencies, authorization/scope checks, per-client exposure, execution
behavior (including retries, idempotency, timeout/cancel and disconnected
states), and verification evidence. The available PDF families are not
substitutes for these records. The pinned source and committed input
declarations are now recovered; the live listings, output/error contracts,
deployment revision and per-caller authorization evidence remain missing.
This is the remaining **0B reconciliation deliverable**, not a license to
fill runtime facts from historical counts.

#### 3.1.1 Consolidated requirements and dependency map

This table reconciles the supplied plans, PDFs, implementation evidence, and
the Letterblack UI Branding README with its `letterblack-ui-system` and
`letterblack-workbench` skills. `Documented` or `historical` evidence is not
current runtime verification. The companion governance contract remains
separate in `Plan/01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md`.

| Requirement / reconciliation | Agreed rule and conflict resolution | Stage and dependency | Evidence still required |
|---|---|---|---|
| Governance and job authorization | BirdEye is master for task/workflow and execution orchestration. The complete LBE CLI feature/tool set is to exist through BirdEye's clone, and LBE governance applies to every execution. Project registration supplies exact workspace identity/scope; it is not a governance exemption. | 0A responsibility boundaries; 0B full clone feature/tool inventory and dispatch reconciliation; 0C enforcement and isolation proof. | Reconcile all execution routes and the existing registration behavior; do not introduce a separate guard or modify upstream LBE CLI. |
| Project/workspace registration | The user registers each individual project directory through the existing registration owner. No automatic drive-wide indexing, automatic root discovery, parent/sibling expansion, or hardcoded workspace roots. The assistant's historical suggestion in `plans.pdf` to catalog everything was corrected in that conversation and is superseded. | 0B contract; implement only in Stage 2 after 0C. Depends on the existing Control Center flow, root/source registry, and path resolver. | Recover exact registration UI/API and `sources.json` schema; verify registered-root enforcement without reading production registrations. |
| Registration layers | Project root, task contract, MCP server, OAuth/client, machine, and capability registration are separate records and permissions. One does not imply another. | 0A/0B architecture; Stage 2 implementation. | Reconcile existing schemas and call paths; no duplicate registry. |
| Indexing and retrieval | Existing EYES Workspace, Memory and Skills domains remain distinct. Project Memory supplies historical decisions; indexed agent sessions/logs supply working history; BirdEye intent, test reports and receipts provide continuity and accountability. GPT-Knowledge is retired. Optional knowledge_route/local_projects are only for a separately user-configured local knowledge root. | Do not make LBE a second execution controller or use a local knowledge root as a substitute for historical Memory. Read-only discovery does not require manual registration; applicable governed project work uses the existing BirdEye intent ledger. | Preserve current EYES and session-source ownership; retrieve progressively and verify current source/runtime separately from historical conclusions. Do not add a knowledge repository, indexer, queue or duplicate registry. |
| MCP inventory and caller exposure | Historical source evidence: the pinned source declares 37 base tools; standard HTTP adds five loop tools, cloud HTTP adds one internal ingestion tool, and loop stdio lists 44 entries with 42 unique IDs. The historical PDF's 44/26/18 listing is a separate snapshot. | All `loop_*` tools and loop-specific entrypoints/state are excluded from the new workspace. Remaining source counts are not live Oracle or per-client listings; do not infer availability or authorization. | 0B closure covers retained migration candidates: reconcile revision/profile, schemas, per-client listing, caller tiers and LET-108 owner decision before any invocation. See §3.1.4. |
| Creative governance | Preserve Creative Director authority over subjective craft and sign-off; the existing LBE clone governs all execution. The canonical `BirdEye_Creative_Governance_Plan_2026-11-15.docx` is recovered read-only from `D:\indexing\Governence_Tools_system\index` (SHA-256 `1F4C1A5A2265379A5FD919BBC90B54FE7433141B7A04414075EDED934DBDCDF1`). It is a discussion draft/proposed roadmap; its five-second timing ranges are illustrative. | No active Motion-specific skill, evaluator, fixtures, or pilot was found in the reviewed packages. Creative criteria do not become universal policy. | Use approved artwork and explicit motion intent for a future pilot; separate deterministic technical checks, specialist recommendations, and human approval. |
| Letterblack UI package | The README, `letterblack-ui-system`, and `letterblack-workbench` are UI/workbench guidance, not a BirdEye MCP catalog, service, authority, or permission to add tools. Reuse their UI patterns only when extending the existing Control Center and its verified APIs. | Architecture constraint now; UI implementation only in a later approved stage. | Recover the actual Control Center source/API before UI changes; keep proposed workbench capabilities out of the BirdEye inventory. |
| Build and release | The current `build.py` is a read-only Stage 0 preflight, not the future one-command functional build/release pipeline. Do not claim acceptance from its manifest check. | Preflight belongs to 0C; the complete build, tests, isolation validation, and release assembly belong after 0A–0C and source recovery. | First prove isolation and recover real components/dependencies; then define executable acceptance tests and owner-controlled packaging. |
| Cline execution/result dependency | Preserve the owner-reported Cline task-result integration lead in `BIRDEYE_LBE_AUDIT_RECOVERY.md`. It is not currently established as a BirdEye tool, public Cline API, or Cline login capability. | 0B recovers the existing owner/interface contract; integration verification follows 0C. | Obtain the contract and source through the existing authorized route. No replacement runner, gateway, duplicate provider adapter, or credential inspection. |
| Browser interaction and evidence | The 30 November VS Code action trace used local `computer-use`/CUA. Static inspection of the installed Codex VS Code extension also found a distinct Chrome-plugin/`node_repl` path with Playwright-backed tab control and a separate `cua_repl` mode. OpenAI's SDK driver contracts and Codex App Server transport are separate public references; details in §3.1.5. | No Codex browser-plugin runtime was invoked or verified; no evidence establishes BirdEye deployment or route behavior. The public Playwright Interactive skill's current sandbox-disabled requirement is incompatible with BirdEye's boundary. | 0B: recover Browser Agent source and its local runtime separately from the relay; record the relay's retirement boundary, owner, exposure and current state. 0C: verify all-execution clone dispatch and all four isolation boundaries before execution. |
| Stage allocation | 0A defines BirdEye/clone responsibility boundaries; 0B inventories complete LBE CLI feature/tool parity, all-execution dispatch and the full tool map; 0C verifies runtime behavior, isolation, permissions, and tool readiness. | Stage 1 continues the existing clone model after 0A–0C; it is not a separate-product integration. Stages 2–5 are verification, BirdEye connectivity/integration, owner-controlled activation, then confirmed legacy deactivation/cleanup. | Source execution and app tests remain gated by 0A/0B reconciliation and 0C acceptance. Activation requires explicit owner authorization; cleanup requires verified replacement and rollback evidence. |

#### Requirements dependency chain

```text
Registered workspace path ──→ exact workspace ID / LBE intent match
       ↓
LBE-governed invocation of existing BirdEye indexing capability
Unmatched intent ────────────→ no indexing trigger; execution remains LBE-governed
                                    │
User registers one project directory
        ↓ existing Control Center / root-source registry (schema to recover)
Resolved project identity and bounded path
        ↓ agent registers intent for the exact workspace ID
LBE-governed invocation of existing BirdEye indexing capability
        ↓ existing BirdEye transport and receiver (contracts unverified)
Oracle receiver → durable acknowledgement/replay → canonical EYES projection
        ↓
Workspace / Memory / Skills retrieval and existing consumer interfaces
        ↓
Independent verification → owner-controlled release and integration
```

Machine/client/capability registrations remain separate dependencies. A user
registered project is not implicitly a registered MCP client or task, and a
registered machine is not proof of executable access. Any unresolved stage
edge blocks the dependent work; no tool redevelopment or migration begins
until the 0A/0B architecture is reconciled and 0C boundary evidence passes.

#### 3.1.2 Stage 0B evidence update — VS Code browser interaction (30 November 2026)

**Observed tool chain (this session only).** The VS Code Copilot session used
the `computer-use` MCP server's `exec_js` tool and its documented `cua` API.
The trace used `cua.listWindows()` and `cua.getApp(...)` to bind Google Chrome,
`getAXState()` to inspect the native accessibility tree, and `scroll`,
`click`, `pressKey`, `setValue`, and `getScreenshot()` for targeted UI
interaction and observation. The target was Chrome running in the user's
profile, displaying Linear issue LET-139. This is local application/UI
automation through accessibility, not evidence of BirdEye server execution.

No Playwright or Puppeteer call appears in the reviewed trace; the
Playwright-capable tool was not invoked. No browser-page DOM or selector
automation was used. This identifies the tool chain for this session only;
it cannot identify an undocumented earlier agent workflow or prove that CUA
is available to BirdEye clients.

**Observed safeguards and outcome.** The exact proposed comment and target
issue were confirmed before submission. The editor contained a
single-character `C` not entered by this agent; it was treated as a possibly
pre-existing draft, so replacement was separately confirmed. Chrome then
reported active user input; the comment text was not entered or
submitted, the draft was not replaced, and no Linear issue record or status
was changed. A blank Chrome tab was opened during navigation recovery and
left open after the existing LET-139 tab was found. These are session
interaction facts, not acceptance evidence for a BirdEye adapter.

**Architecture disposition.** The trace demonstrates a host-side,
accessibility-driven interaction path; after user interruption, the operator
stopped before committing. It does not prove CUA is a superior or deployable
replacement. The canonical source recovery in §3.1.4 identifies BirdEye's
`browser_action` relay path, but does not prove its current deployment or
authorization. The user clarified that the relay alone is to be retired; the
Browser Agent itself remains intended. Do not create a replacement agent from
the CUA observation. Any later browser execution must remain on the owning PC and use an explicitly
selected tab/session. Every browser action remains subject to the existing
BirdEye LBE clone governance; the registered workspace ID is relevant only
when the action targets a registered workspace.
All source execution still requires the Stage 0C isolation boundary, and
Oracle must not own a user's browser profile.

#### 3.1.3 Public GitHub pattern review — references, not adoption (30 November 2026)

This review used public upstream files only; no BirdEye source, credentials,
or private project content was sent to GitHub. The references below are pinned
to the inspected commits.

| Upstream reference | Verified pattern | Fit and limitation |
|---|---|---|
| [MCP reference filesystem server: allowed directories](https://github.com/modelcontextprotocol/servers/blob/b502fd9fc711de7285977396db3b8a732d1c9f64/src/filesystem/allowed-directories.ts) and [path validation](https://github.com/modelcontextprotocol/servers/blob/b502fd9fc711de7285977396db3b8a732d1c9f64/src/filesystem/path-validation.ts) | The server reports effective roots and their source, can confine client-provided Roots to operator-configured directories, resolves roots, and has Windows-specific checks for alternate data streams, device names, and ambiguous trailing dots/spaces. | Useful reference for path-boundary cases and diagnostics, not an OS sandbox. Client Roots can replace command-line roots for older protocol clients unless explicitly confined; therefore Roots must never register a BirdEye project or broaden its user-approved scope. No code is copied or adopted. |
| [Microsoft Playwright MCP README](https://github.com/microsoft/playwright-mcp/blob/5acc195d2e4ebb9283d3465e765082bbb7a6544c/README.md) | Uses structured accessibility snapshots; its browser extension can connect to existing tabs and logged-in browser state, alongside isolated or persistent managed profiles. The documentation describes `allowUnrestrictedFileAccess` as a convenience guardrail, not a security boundary. | Closest public reference for accessible web-page interaction with an optional existing-Chrome connection. It does not establish integration with BirdEye or LBE/A1; attaching to an authenticated profile carries broad user-data exposure and requires explicit tab/session scope. Candidate for later comparison only. |
| [Chrome DevTools MCP README](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/b4a7e6b4986e5820532a423dbc5dd14f363a1612/README.md) | Uses Puppeteer to control and inspect live Chrome; its README warns that clients can inspect, debug, and modify browser data. Usage statistics are enabled by default, with an opt-out. | Not selected: the broad DevTools surface and default telemetry do not satisfy the present local-only, least-exposure requirement without additional verified controls. |
| [Playwriter README](https://github.com/remorses/playwriter/blob/c79904459577fd187b9a0b48485c8a35abc32a0c/README.md) | Connects through a Chrome extension to the user's running browser and exposes Playwright interaction; the README describes a local WebSocket relay, optional remote tunnels, anonymous usage telemetry, and explicitly says remote control is not a sandbox. | Not selected: it is another relay with broad browser access and optional network exposure, and would duplicate the suspended relay before its owner/source is recovered. |
| [MCP Python SDK README](https://github.com/modelcontextprotocol/python-sdk/blob/77001c96f9507be0f4d009b83210a384a5e08bda/README.md) | The current SDK presents typed tool functions through `MCPServer` and declares Python 3.11+ support. | Not selected as a BirdEye dependency: the declared Test minimum is Python 3.10 and the authoritative BirdEye server language/source is unresolved. Do not upgrade or introduce an SDK based on an example. |

**Disposition.** Microsoft Playwright MCP and OpenAI's structured driver
contracts remain comparison references, not approved BirdEye dependencies.
The installed Codex extension's Chrome-plugin instructions, Codex App Server
transport, and CUA are distinct mechanisms; none is interchangeable with the
BirdEye relay or a substitute authority. The existing BirdEye `browser_action`
and relay source are recovered in §3.1.4. Compare implementations only after
the relay/plugin runtime, owner, LBE/A1 authorization, explicit user-selected
tabs, local transport, interruption/recovery behavior, and independent
effect/denial evidence are established. Until 0C passes, do not invoke or
broaden browser automation.

#### 3.1.4 Canonical source recovery and declared tool inventory (30 November 2026)

**Provenance and boundary.** The repository README identifies
`Letterblack0306/Letterblack_BirdEye` as the canonical BirdEye repository and
its committed source as authoritative for that revision. The current `main`
HEAD resolved to `47a9c7f0829af9639750dd9c2eec7fe933dd9631`, dated
27 October 2026. The review was read-only against that pinned revision. No
repository checkout, source transfer into `Test`, configuration-value or
credential read, application invocation, or application test occurred. The
commit message claims 236 pytest tests and transport/auth assertions passed;
that is historical commit text, not independently verified evidence.

The committed declarations establish 37 base tools in `mcp_server.py`.
Historically, In the historical source, `http_mcp_server.py` adds five `loop_*` tools and, only in its cloud profile,
one `remote_index_ingest`; source-level counts are therefore 42 for standard
HTTP and 43 for the cloud profile. `loop_mcp_server.py` returns 44 list
entries: the same 37 base definitions plus seven loop-server entries, of which
two duplicate the existing `workspace_run` and `workspace_run_sequence`
names, leaving 42 unique IDs. These counts describe historical source composition only; loop-related entries are not part of the migration target. No live Oracle/client
`tools/list` was obtained. The 28 November PDF's historical 44/26/18 count is
not reconciled to this commit.

There is no separate root `source-tool-catalog.json` in the pinned repository
listing: the declarations reside in `mcp_server.py` and its imported
adapters. Do not create a parallel catalog. MCP input schemas are declared,
but output/error schemas are not consistently declared, and the per-client
exposure/permission map is not in this source snapshot. In the table,
`s`, `i`, `n`, `b`, `a[s]`, and `o` mean string, integer, number, boolean,
array of strings, and object; `*` is required; `?` is optional. Types,
enums, and bounds shown are the pinned input declaration. `R` means
read-oriented but still requires scoped authorization; `C` means
conditional/user-requested or external effect; `P` means privileged or
mutating; `I` means internal-only. These are recommended boundaries, not
proof of current exposure or authorization.

| Tool ID | Pinned input schema | Responsibility, dependencies and execution behavior | Recommended exposure / unresolved acceptance |
|---|---|---|---|
| `linear_status` | none | Reports connection and write-policy state through `linear_gateway.py`; the credential is stored with Windows DPAPI and is not returned. | R; owner-only connection metadata; verify actual caller tier without reading the secret. |
| `linear_search_issues` | `query:s*(1..200), limit:i?(1..25)` | Read-only Linear GraphQL issue search through the shared gateway. | R/C; external service and project data; verify user scope and the LET-107/LET-108 integration issue. |
| `linear_get_issue` | `id:s*(1..80)` | Read one issue and its selected metadata through the shared gateway. | R/C; external service; verify team and data scope. |
| `linear_list_projects` | `limit:i?(1..25)` | List Linear projects through the shared gateway. | R/C; external service; verify caller scope. |
| `linear_create_issue` | `title:s*(1..250), description:s?(<=15000)` | External mutation; source requires an explicit enabled-team write policy and otherwise returns `LINEAR_WRITE_DISABLED`. | P; remain disabled absent owner authorization; verify policy and receipt before any write. |
| `linear_update_issue` | `id:s*(1..80), title:s?(1..250), description:s?(<=15000)` | External mutation; source requires enabled-team policy and checks the target issue's team. | P; remain disabled absent owner authorization; verify policy and receipt before any write. |
| `browser_action` | `action:s*` in `tabs,open,navigate,snapshot,click,type,press,select,scroll,screenshot,back,forward,reload,close,status`; optional `request_id,tab_id,expected_url,url,ref,selector,text,value,key:s?`, `append,active:b?`, `x,y:n?`, `frame_id:i?`, `wait_seconds:n?(0..25)` | `browser_mcp.py` routes through `workspace_run` to `browser_tool.py`, loopback relay, installed browser extension and current Chrome profile; returns execution receipt and validates screenshot hash. Mutating requests use stable IDs and must be reconciled after uncertain results. | C/P; owning PC only, exact user-selected tab and expected URL, least exposure to profile data. The user intends to retire this relay, not the Browser Agent; source and current availability are unverified. Do not make Oracle/config changes now; do not use this route for local tests. |
| `chatgpt_share_extract` | `url:s*, max_messages:i?(1..2000, default 100), save:b?(default false)` | Fetches messages from a public ChatGPT share URL; optionally stores the conversation in BirdEye local state. | C; explicit URL and explicit save approval; external network and retained conversation data. |
| `knowledge_route` | task:s* | Optional task-to-document routing inside a user-configured local knowledge root. It is not the Project Memory or agent-session retrieval path; no configured root is not a blocker for historical retrieval. | R; read-only, scoped to the configured local root; verify authority and freshness. |
| `knowledge_read` | `reference:s*` | Reads a complete knowledge document after resolving and confining the path to the configured knowledge root. | R; potential sensitive-content disclosure; test traversal denial and caller scope. |
| `birdeye_search` | `query:s*, max_results:i?(1..200), extensions:s?, roots:s?, path_prefix:s?, verify_freshness:b?` | Searches indexed EYES/SQLite state; optional freshness verification compares live metadata and may refresh changed candidates before matching. | R/C; registered roots only; characterize refresh side effects, staleness and path confinement. |
| `birdeye_inspect` | `path:s*, start_line:i?, end_line:i?` | Reads one indexed file by virtual `root/relative` path, optionally sliced by lines. | R; registered-root and content authorization; verify no path escape or stale-source claim. |
| `birdeye_verify_hash` | `path:s*, sha256:s*` | Computes a full-file SHA-256 for one configured physical file; documented as read-only and generation-neutral. | R; configured path only; verify path resolution and no journal/generation changes. |
| `birdeye_roots` | none | Returns root metadata, classes, paths, enablement and status, grouped into workspace/knowledge/memory/skills. | R/C; sensitive path/topology metadata; disclose only to authorized callers. |
| `birdeye_status` | none | Reports EYES health, projection/replay status and legacy-storage retirement state. | R; health observation only; do not infer service availability from a stored status flag. |
| `eyes_rebuild` | `domain:s*` in `workspace,memory,skills` | Rebuilds one disposable query projection using canonical EYES data. | P/I; maintenance-only write; require owner authorization, generation/receipt checks and isolated regression. |
| `eyes_retirement` | `activate:b?` | Evaluates the legacy retirement gate and can set the retirement marker when all checks pass. The source gate hard-codes several behavioral checks as false pending evidence. | P/I; no broad agent exposure; preserve fail-closed gate and verify actual switch/effects only after 0C. |
| `memory_recall` | `query:s*, k:i?(1..100), include_reasoning:b?` | Retrieves historical evidence/derived memory via the external `memory.api` service. | R/C; historical and potentially sensitive content; keep reasoning excluded unless authorized. |
| `memory_search` | `query:s*, mode:s?(hybrid,semantic,text,phrase,identifier,title), k:i?(1..100), include_reasoning:b?, conversation_id:s?` | Searches historical Memory through supported retrieval modes. | R/C; same external Memory dependency and user scope; verify provenance and query isolation. |
| `memory_timeline` | `conversation_id:s*, include_reasoning:b?` | Reads a conversation's chronological canonical messages. | R/C; conversation-level authorization and reasoning-content restriction. |
| `memory_conversation` | `conversation_id:s*, include_reasoning:b?` | Reads a complete historical conversation and derived memory. | R/C; high-volume sensitive content; verify authorization, output bounds and provenance. |
| `memory_message` | `conversation_id:s*, node_id:s*` | Reads one canonical historical message and associated provenance. | R/C; conversation-level authorization. |
| `memory_related` | `conversation_id:s*, node_id:s?, k:i?(1..100)` | Retrieves related messages/memory for a conversation node. | R/C; preserve source and conversation boundaries. |
| `memory_sources` | `conversation_id:s?, node_id:s?, memory_id:s?` | Resolves source/provenance records for a message or memory item. | R/C; verify that provenance lookup cannot broaden content access. |
| `skills` | `operation:s?` in `catalog,query,fetch,resource,resolve,fetch_locked,relock,complete_task,promote,check_drift,status`; additional optional fields `query,requested_intent,prefix,rel,skill_path,offset,max_results[1..50],chunk_chars[200..12000],max_bytes[1..1048576],workspace_root,task,domain,reason,fetch_top[1..5],max_total_bytes[1..5242880],requested_by` | One shared Skills index; supports read/discovery and task/domain locks, resource fetches, relocking, completion and promotion. `resolve`/`fetch_locked` bind task scope; instructions do not grant execution authority. | Mixed R/P; read operations may be task-scoped, but `relock`, `complete_task`, and `promote` mutate task or registry state and need distinct LBE permissions. |
| `workspace_identity` | `workspace:s?` | Reads workspace identity/revision through `workspace_identity.py`; selected machine-qualified targets may route through the existing SSH adapter. | R; exact registered project/machine only; no auto-registration or fallback to another PC. |
| `image_generate` | `prompt:s*, provider:s?(auto,openai,gemini), model:s?(gpt-image-1,gpt-image-1-mini,gpt-image-1.5), size:s?(1024x1024,1024x1536,1536x1024), destination:s?` | Calls a configured external image provider and saves verified image bytes locally. | C/P; separately owned image engine, explicit creative/user authorization, credential and network boundary; provider availability is not proven. |
| `image_deliver` | `destination:s?, format:s?(png,jpg,jpeg,webp), source_path:s?, base64_data:s?, sha256:s?` | Persists image bytes from a local path or Base64 input and can verify the digest. | P; local filesystem write; verify destination confinement, overwrite behavior and receipt. |
| `workspace_run` | `workspace:s*, argv:a[s]*, timeout_seconds:i?, request_id:s?, task_id:s?, requirement_id:s?, intent:s?, capability:s?, context_evidence:o?` | Calls the shared `workspace_bridge.run_command`; may target local or configured machine-qualified SSH workspace and returns execution evidence. | P; the source description says the private MCP request is the execution authority and no secondary gate is required. This conflicts with the confirmed requirement that all execution is LBE-governed. Reconcile the route through the existing BirdEye clone; do not add a wrapper. Source execution still requires the applicable isolation gate. |
| `desktop_action` | `action:s*` in `capture,cursor,move,click,type`; optional `x:i,y:i,button:s?(left,right,middle),text:s?(<=1000),max_width:i?(64..1920),client_id:s?,reference_id:s?,force_full:b?` | Starts `desktop_surface.py` via `workspace_run` path; capture writes a temporary image, returns image/evidence metadata and removes the temporary file. | P; interactive desktop and local user data; owning PC, explicit action authorization, and independently observed effect required. |
| `workspace_run_sequence` | `workspace:s*, commands:a[o]*` where each command requires `argv:a[s]*` and may include `timeout_seconds:i,step_id:s`; optional `stop_on_failure:b,request_id:s,task_id:s,requirement_id:s,intent:s,capability:s,context_evidence:o` | Runs ordered steps through `workspace_bridge.run_sequence`, stopping at the first failure by default. | P; route every step through the existing clone lifecycle; inspect every step and reconcile uncertain completion. |
| `workspace_command_history` | `limit:i?, workspace:s?` | Reads recent command-journal entries, optionally filtered by workspace. | R/C; execution-history and path metadata; restrict to authorized workspace/user. |
| `revision_status` | `workspace:s?` | Reads Git/worktree status for a workspace; may use the machine SSH adapter for an explicit remote target. | R; exact registered target only; no silent cross-PC fallback. |
| `local_projects` | project:s? | Resolves optional project mappings under a user-configured local knowledge root and compares them with live registered BirdEye workspace roots. It is not a GPT-Knowledge dependency and does not register/index roots. | R/C; potential path disclosure; explicit project selection and no registration/scan side effect. |
| `llm_status` | none | Reports the managed FreeLLMAPI gateway state through `llm_gateway_bridge.py`. | C; gateway/runtime metadata; external capability remains excluded from the November stabilization scope unless re-authorized. |
| `llm_models` | `limit:i?(1..200)` | Lists model identifiers available through FreeLLMAPI. | C; external provider/config metadata; same scope restriction. |
| `llm_generate` | `prompt:s*, model:s?(default auto), max_tokens:i?(1..4096)` | Sends prompt content through the managed LLM gateway. | C/P; possible external disclosure and credential use; do not expose by default or route secrets without explicit authorization. |

**Additional existing interfaces (not part of the 37 base tools).**

| Tool/interface | Identity and schema | Owner/dependency and execution boundary |
|---|---|---|
| Loop routing (historical source; excluded from target) | `loop_register(loop_id:s?, thread_url:s*, browser_profile:s?, cdp_endpoint:s?, page_id:s?, workspace:s?, relay_host:s?, relay_port:i?, relay_tab_id:s?, status:s?)`; `loop_get(loop_id:s*)`; `loop_list(status:s?)`; `loop_update(loop_id:s*, thread_url:s?, browser_profile:s?, cdp_endpoint:s?, page_id:s?, workspace:s?, status:s?, last_message_hash:s?, last_action_id:s?)`; `loop_remove(loop_id:s*)`. | Historical `loop_mcp_server.py` and `loop_registry.py` persist thread routing/cursor state in `state/loops.json`; none of these tools, components, or state are to be migrated or exposed in the new workspace. This row remains only as source-audit evidence. |
| `remote_index_ingest` | Cloud-profile-only declaration with an empty property map and `additionalProperties:true`. | `http_mcp_server.py` dispatches to `oracle_index_sync.py`; operations include `inspect`, `manifest`, `apply`, and `finalize`. Treat as Oracle-internal only. Its permissive schema and mutation-capable apply/finalize path need an explicit internal contract; it is not an agent capability. |
| Diagnostic HTTP bridge | Authenticated loopback REST, `GET /health` and `POST /diagnostic`; JSON `DiagnosticRequest` is validated by `workspace_bridge_server.py`. | Not an MCP tool. It exposes a bounded set of Git diagnostics and pytest through `workspace_bridge.py`, requires a bearer token, and refuses non-loopback binds. Runtime bind/auth and LBE/A1 integration remain unverified. |
| Browser relay and extension | Existing loopback relay routes, durable browser command journal, extension operations/heartbeat, and current Chrome profile; exact browser input contract is `browser_action` above. | Local owning-PC adapter, not a second reasoning authority. `docs/browser-tools.md` documents October 2026 acceptance, including screenshots, effect checks and restart reconciliation; the receipts and active installation were not independently inspected. |
| HTTP MCP transport | `http_mcp_server.py`, Streamable HTTP at `/mcp`; source defaults to loopback and rejects non-loopback binds. Bearer auth is conditional on `BIRDEYE_HTTP_TOKEN`; `/health` is exempt. | Reuses the BirdEye registry and dispatch. Loop-related declarations are excluded from the new workspace; the cloud-profile internal ingestion path remains a separate unresolved interface. Current Oracle deployment, token configuration and external tunnel are not verified. |
| Control Center and watcher | Existing `control_center.*`, `control_center_api.py`, `app_gateway.py`, and `birdeye_watcher.py` source components. | Non-MCP UI/API and background observer; do not count routes as MCP tools or introduce replacement services. Their current deployment and user-registration flow remain to be reconciled. |

**Source-backed defects and architecture conflicts to resolve before any
tool redevelopment:**

1. `ARCHITECTURE_CONTRACT.md` says Oracle hosts the one canonical BirdEye
   MCP service and MAIN/MINI are independent consumers. The README and server
   source also describe local BirdEye execution profiles and multiple
   stdio/HTTP entrypoints. Treat Oracle-only ownership as settled; reconcile
   which existing profile is deployed and whether the alternate entrypoints
   are transports or independent authorities. Do not deploy or remove one.
2. The generic execution schemas and `workspace_bridge.py` describe broad
   argv execution and treat the private MCP request as sufficient authority;
   the reviewed BirdEye path does not establish dispatch to its existing LBE
   clone. Owner direction requires all execution to pass through the clone;
   workspace registration determines workspace scope only.
   The historical `loop_mcp_server.py` exposes duplicate generic execution
   definitions with direct dispatch; that entrypoint is excluded from
   migration. Prove the LBE allow/deny path for retained execution routes
   before any call; no reviewed source text or runtime receipt proves it.
3. Source contains fixed environment defaults, including the shared indexing
   path in `eye.py`/`oracle_index_sync.py`, Memory/Skills locations in
   `mcp_server.py`, and the browser relay address in `browser_tool.py`. These
   conflict with dynamic path/endpoint requirements and manual per-project
   registration. Record the exact live configuration and owner before
   proposing a change; never copy production root values into Test.
4. `local_projects` may disclose every project mapping when called without a
   project ID, while `birdeye_roots` returns configured paths. Neither tool
   creates registrations; constrain their read scope and confirm that
   registration remains an explicit user action in the existing UI/API.
5. Tool definitions lack uniform output/error schemas and per-caller
   authorization metadata. Add no new catalog; derive the required
   permission/output contract from the existing all-execution clone flow and
   the actual service listing.

**Disposition.** The browser investigation found BirdEye's existing
`browser_action` implementation routed through a local extension relay and
recording BirdEye execution evidence. It is not a Playwright/Puppeteer browser
MCP or the VS Code CUA path. The user clarified that only this relay is to be
retired; the Browser Agent remains intended. This resolves source identity, not
the replacement execution route, LBE/A1 authorization or runtime acceptance.
Do not change Oracle or migrate/activate a route in this stage.

#### 3.1.5 Codex/OpenAI browser and transport reference investigation (30 November 2026)

**Scope.** This is a read-only comparison of pinned public sources and
installed package metadata. No browser page was shared, and no Playwright
session, Codex browser plugin, browser page, or BirdEye execution route was
invoked; no user credentials or browser contents were read.

| Mechanism | Evidence observed | BirdEye interpretation |
|---|---|---|
| Codex Playwright Interactive skill | The [published skill at `openai/skills` commit `49f948faa9258a0c61caceaf225e179651397431`](https://github.com/openai/skills/blob/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/playwright-interactive/SKILL.md) keeps Playwright browser/context/page handles in a persistent `js_repl` for local web/Electron QA. It explicitly requires `--sandbox danger-full-access` while that workflow is in its current state. | Useful evidence of persistent-handle and iterative QA patterns, not a production browser service or safe BirdEye execution path. Do not enable the skill or weaken LBE/A1/Test isolation to use it. |
| OpenAI structured browser-driver contracts | The [Node SDK contract at commit `0775fb05db02ef108d1a545ddac0d6877837c316`](https://github.com/openai/openai-node/blob/0775fb05db02ef108d1a545ddac0d6877837c316/docs/browser.md) and [Python SDK contract at commit `f5f881e09b3c0bec67a39c869a72cb6c742a10bd`](https://github.com/openai/openai-python/blob/f5f881e09b3c0bec67a39c869a72cb6c742a10bd/docs/browser.md) accept an application-supplied driver; the driver owns the browser, network policy and lifecycle. The SDK exposes only selected driver methods, validates argument shapes, and defines confirmation, URL-policy and cancellation hooks. The Python contract explicitly says the SDK does not access browser profiles or manage sessions. | Strong interface-separation reference: browser engine/driver is local; policy chooses the smallest method set; transport and model reasoning are separate. It is not a native browser service, a user-profile connector, or a drop-in BirdEye dependency. URL callbacks alone do not constrain redirects, popups, scripts or subresources; the Node contract calls for context-level request interception too. |
| OpenAI API computer-use guide | The [official guide](https://developers.openai.com/api/docs/guides/tools-computer-use) demonstrates a caller-defined `exec_js`/`exec_py` function-tool loop around a persistent Playwright or desktop runtime. The caller supplies `executeInSandbox` and manages a bounded response loop. | A reference for explicit tool/runtime boundaries, not evidence that OpenAI provides BirdEye with a local browser engine or transport. The sandbox implementation and its LBE/A1 compatibility would have to be independently proven. |
| Codex App Server and remote control | The installed CLI reports `codex-cli 0.169.0`; its `app-server --help` supports `stdio://`, `unix://`, `ws://IP:PORT`, or `off`, with capability-token or signed-bearer WebSocket auth. `remote-control --help` identifies experimental start/stop/pair commands. At Codex commit `6c7f53890f9078f375869e8d34ec6df70cc6bf55`, [remote-control protocol](https://github.com/openai/codex/blob/6c7f53890f9078f375869e8d34ec6df70cc6bf55/codex-rs/app-server-transport/src/transport/remote_control/protocol.rs) carries JSON-RPC messages in client/stream envelopes with sequence/ack/chunk fields; [websocket transport](https://github.com/openai/codex/blob/6c7f53890f9078f375869e8d34ec6df70cc6bf55/codex-rs/app-server-transport/src/transport/remote_control/websocket.rs) implements enrollment, refresh, pairing, heartbeats, reconnect/backoff and cancellation-aware lifecycle; [auth tests](https://github.com/openai/codex/blob/6c7f53890f9078f375869e8d34ec6df70cc6bf55/codex-rs/app-server/tests/suite/v2/remote_control_auth.rs) check that account-owner changes retire an old relay session. | This is transport/session infrastructure for a Codex App Server, not a browser automation engine. Its remote endpoints are constrained to ChatGPT domains (or localhost), and its auth/pairing model is tied to Codex accounts; do not copy it as BirdEye's WireGuard transport or authority. Reuse only generic protocol lessons after owner review. |
| Installed Codex VS Code extension | Local metadata identifies extension `openai.chatgpt` version `26.51120.50957`. Its static bundle distinguishes browser modes (`plugins`, `cua_repl`, and `unavailable`); plugin-mode instructions construct a browser runtime, call `browser.user.openTabs()`, require an explicit tab ID for `browser.user.claimTab()`, and use a `currentChromeTab.playwright` wrapper. The separate `cua_repl` instructions use desktop interaction. The `getTabContext` contract described in the bundle can include visible unmasked input values and redacts masked fields. | This confirms separate local product paths and highlights profile-data exposure. It is static bundled guidance, not the browser plugin implementation or proof that a plugin/client is installed, connected, authorized, or safe for BirdEye. The supplied “Using your computer and browser” URL redirected to Codex CLI documentation, so it did not verify Chrome-extension internals. |

**Candidate responsibility boundaries (architecture direction only; no
implementation authorized).**

1. **Oracle control plane:** discover/rout existing capabilities and receive
   bounded evidence; do not directly own a local browser session, page DOM, or
   user profile.
2. **Transport:** carry authenticated, scoped requests and receipts between
   Oracle and the owning PC. Reuse the already-approved WireGuard route only
   if its current owner, endpoints and runtime are verified; transport
   authentication is not LBE/A1 authorization. Do not create a second relay.
3. **Local authorization and session management:** reconcile the existing
   clone's all-execution dispatch and preserve its established lifecycle;
   maintain
   explicit session, context and tab identities; support cancellation,
   stale-handle errors, disconnect/recovery and user-takeover pause. No
   implicit tab/profile selection. The LBE audit service remains a separate
   workspace-audit interface.
4. **Distinct execution surfaces:** managed Playwright contexts are isolated
   test/app-owned sessions, not a default route into the user's signed-in
   profile. Extension-attached Chrome tabs are a separate, higher-sensitivity
   surface requiring an explicitly selected tab and narrow method allowlist.
   CUA/desktop accessibility is a separate capability for native UI, not a
   fallback that silently broadens browser permissions.
5. **Evidence and acceptance:** record request/action identity, selected
   target, outcome and independently observed effect; hash screenshots when
   captured, and avoid sending raw page text, form values or credentials to
   Oracle unless explicitly necessary and authorized. A transport receipt or
   successful tool return is not proof of the user-visible result.

**Next Stage 0 deliverables.** In 0B, recover the Browser Agent's source,
ownership and local execution contracts separately from the relay; record the
relay retirement boundary and compare existing browser and desktop adapters
with the TryCUA lifecycle patterns. Do not restore or execute the dirty
historical archive. In 0C, verify clone behavior for all execution routes and
filesystem, process, network and credential boundaries before any browser
or desktop process is launched. Stage 1 may prepare a comparison/acceptance matrix only
after those gates; implementation remains later-stage work. No Oracle, SSH or
WireGuard changes are in scope.

#### 3.1.6 Corrected Browser Agent and local CUA integration map

**Owner clarification and provenance.** On 1 December 2026, the user clarified
that only the Browser Agent relay was intended for retirement; the Browser
Agent itself remains an intended BirdEye capability. This supersedes the
whole-agent hold interpretation in earlier notes. The active
`D:\Developement\_Brwoser_agent\Browser_Agent` directory contains only an
`AGENTS.md` status marker, not an active runtime. After the user's
clarification, the marker was corrected through the authorized route to state
that only the obsolete relay was retired. The correction does not restore,
reactivate, or prove availability of the Browser Agent.

The historical source at
`D:\Developement\_Brwoser_agent\_backup\Browser_Agent_20261122_pre-ide` has
Git HEAD `eb81682d1488edd50ec6cd4395a45aa6d8f49762`, but its working tree has
many modified files and untracked content. Treat it as a dirty historical
reference, not the active or canonical runtime. It was inspected read-only;
nothing was restored, copied, installed, or executed.

| Component | Read-only evidence | Disposition and gap |
|---|---|---|
| Browser Agent coordinator | Archived `agent-session-runtime.js` registers browser operations with the existing session executor; `AgentSessionRuntime` exposes stop/cancel and persists session events/state. | Retain the existing Browser Agent identity and decision continuity. Reuse the verified session lifecycle where authorized; do not create a second reasoning agent. Historical code and dirty-tree state do not prove current runtime or LBE/A1 enforcement. |
| Browser execution | Archived `browser-tool-runtime.js` uses Chrome DevTools Protocol, exposes browser snapshots/actions, and can report observed state changes. | This is a DOM/CDP browser path, not Windows accessibility. Its target selector can fall back to a current/owned/first nonblank page when no exact target is supplied; future calls must require an explicitly user-selected tab ID and expected URL. |
| Authenticated browser profiles | Archived `browser-profile-discovery.js` enumerates Chrome profiles and recommends the last-used profile; the Browser Agent relay source reads a selected chat tab. | The TryCUA sample creates its own contexts/profiles and does not test a signed-in user session. Profile enumeration or “last used” defaults are not consent. Test only a user-selected tab/profile and origin after isolation verification. All actions remain LBE-governed; do not expose profile lists or session contents to Oracle. |
| Native Windows accessibility | The TryCUA Python worker exposes PyAutoGUI screenshot, mouse and keyboard operations. No Windows UI Automation/accessibility-tree primitive was found in that worker or the archived Browser Agent browser runtime. | The required Windows accessibility path remains unverified and is not supplied by these codebases. Identify an already-authorized local UIA adapter before testing; do not invent a second agent or assume coordinate input is accessibility. |
| Execution and cancellation patterns | TryCUA uses persistent per-run workers, bounded operations, run IDs/events/artifacts, cancellation, worker shutdown, and an input-release attempt; failure to release input blocks later desktop runs. The archived Browser Agent has session stop/cancel and event-state patterns. | Reuse these patterns as design inputs for one BirdEye task with surface-specific workers. Propagate cancellation, distinguish completed/failed/cancelled/unknown, verify cleanup, and preserve operation receipts. Worker processes and Node/Python execution are not security sandboxes. |
| LBE/A1 boundary | The archived `governed-terminal.js` calls `@letterblack/lbe-exec` for shell execution. Browser and desktop tool handlers are registered separately; no evidence proves their operations pass through the complete BirdEye clone. | A shell wrapper or installed package is not proof of all-execution dispatch. Reconcile every route and the complete clone feature/tool set; do not add another gate. Source execution still requires verified isolation. |

**Single-coordinator target — architecture only.**

```text
One BirdEye task/decision coordinator and parent receipt
        ↓
Complete BirdEye LBE clone lifecycle for all execution
Exact registered workspace identity for workspace-bounded operations
        ↓
Explicitly selected surface and target
   ├── Browser Agent's local browser runtime (relay is the retirement target)
   └── Windows accessibility/CUA adapter (implementation and LBE route unverified)
        ↓
Surface-specific observations, cancellation and cleanup
        ↓
Correlated evidence and independent effect verification
```

Browser and native operations may be mixed sequentially within one parent task,
but each operation records its adapter, target, request ID, authorization
decision, observed effect and cleanup outcome. Require fresh target
identification at every handoff. Pause on user takeover; cancellation must
reach all active workers; never fall back silently between browser and desktop.
Do not use profile auto-discovery, the relay path, or unverified
`desktop_action` routes as a substitute for explicit scope. No route is
authorized for local tests until the applicable isolation gate passes.

**Controlled-test gate.** Test execution remains blocked: the latest preflight
reports all-execution clone dispatch and filesystem, process, network and credential
isolation as unverified, and `Test/AGENTS.md` prohibits app tests before those
controls are independently verified. The user-tagged `O:\machines.json` was
read without copying values; JSON parsing fails with an unexpected end under
`machines` (reported at line 21). It was not modified; no SSH or VPN changes
were made. Neither the Windows accessibility path nor authenticated-session
behavior has been tested. After the existing clone's all-execution dispatch and isolated
test surface are evidenced, local acceptance must verify: a harmless Windows
UIA tree inspection and cancellation/input release; an explicitly selected
authenticated browser tab and allowed origin without reading credentials or
cookies; and one correlated browser-to-desktop handoff that pauses on user
takeover and propagates cancellation. Resume controlled local tests only after
the execution gate passes.

#### 3.1.7 LBE source and enforcement discovery across capabilities

The existing BirdEye clone must provide the complete LBE CLI feature/tool set
and govern every BirdEye execution. Workspace registration defines scope for
workspace-bound operations but does not exempt other actions. The
dependency-ordered P0-P6 plan remains active; browser work does not replace Oracle/EYES ingestion,
workspace/search, Memory/Skills, MCP, machine adapters, or
verification/evidence recovery.

Read-only local discovery on 1 December 2026 found:

| Evidence | Finding and boundary |
|---|---|
| `C:\Agents-Memory-Tool-v6-integration` | LBE Guard Inspector source candidate at HEAD `c8d9bc1c7811118888704faee457d0610125aa1e`, branch `agent/cli-validation`; 299 dirty worktree entries, including deleted acceptance documents. Its `docs/CURRENT_STATUS.md` is dated 18 September and describes `main` as canonical, which does not match the observed checkout. Do not edit or treat this worktree as a clean release baseline. |
| `.lbe\governance\implementation-gates.json` | Current snapshot SHA-256 `87922528D5C9981D245763BA38D2E4200BE0DF28547017EC0A3362A82EEB5A12`: status OPEN, active slice `LBE_OWNED_RUST_TUI_PRODUCT_SURFACE`, `implementation_allowed=true`. This is not authorization for BirdEye boundary tests. The active plan path is absent; the configured intent-ledger path is absent, the active intent is not registered at the existing ledger path, and the active index revision remains a placeholder. Its main-worktree/head requirements also conflict with the observed branch and worktree. No separate owner-authorized ISO-01..04 certification route was found in the reviewed current gate documents/scripts/tests. No LBE product CLI or test suite was invoked. |
| Installed `lbe-guard-inspector` 2.0.3 | Its `direct_url.json` points to the absent `C:\MCP Local\Letterblack_BirdEye\LBE_Presistent_Agent_wall`. The installed `runtime\authorization_resolver.py` and `mode_controller.py` match the source checkout by hash, but `product_entry.py` does not; the installation is not proven to represent the active canonical runtime. |
| `lbe` command resolution | `Get-Command lbe` resolves to `C:\Users\prave\AppData\Roaming\npm\lbe.cmd`, which calls the missing `C:\Agents-Memory-Tool-v6-integration\apps\lbe-ink\src\main.js`. A separate Python entry point exists at `C:\Users\prave\AppData\Local\Python\pythoncore-3.14-64\Scripts\lbe.exe`, but is not on the resolved command path and was not invoked. Its installed package metadata points to the absent `C:\MCP Local\Letterblack_BirdEye\LBE_Presistent_Agent_wall`. No active LBE runtime was established. |
| Existing test instructions | The source README and `run-tests.ps1` specify `python -m pytest -q`. These are package tests, not an OS-isolation suite. They were not run: no valid, scope-matched owner authorization or boundary-certification route was established, and the active machine gate concerns the separate LBE TUI slice. |

Static inspection confirms a policy-level route: the mode controller derives
capabilities; the authorization resolver returns `ALLOW`, `DENY`, or
`ESCALATE`; and the governed tool orchestrator checks registration, arguments,
authorization, handler execution, and receipts. Workspace handlers also
contain application-level path checks. This does not establish an OS sandbox
or prove that BirdEye browser, desktop, MCP, process, network, or credential
operations are all routed through this authority. The reviewed source contains
process-launch paths, and no Windows AppContainer, restricted-token, or Job
Object enforcement implementation or corresponding isolation-test contract
was found in the reviewed files.

**Exact Stage 0C gap.** The existing clone's source-to-runtime dispatch and
outcome behavior for all execution are not reconciled. Workspace registration
defines workspace scope, but no execution route is exempt from governance.
Filesystem, process, network, credential, and environment isolation have not
been independently tested. Do not add a separate guard or sandbox in Test.
Preserve the existing clone lifecycle and verify all-execution dispatch
before source execution. No LBE source, global
environment, Oracle, SSH, WireGuard, or production configuration was changed.

#### 3.1.8 LBE capability and governance-intelligence preservation (7 December 2026)

This is a Stage 0B source-reconciliation addendum to the existing plan and to
LET-129/LET-98, not a separate migration architecture. It preserves evidence
and ownership decisions; it does not authorize transfer, import, execution,
indexing, or redevelopment.

**Evidence boundary.** Read-only indexed-source inspection on 7 December
found the MINI LBE root reporting 2,908 indexed files, 67 size-limited
unresolved files, and one unreadable file. Its status says CURRENT, but
`last_started_at` is 7 December while `last_completed_at` is 28 November.
Treat this as a stale/inconsistent indexed snapshot, not proof of parity with
the original MINI checkout or of active runtime behavior. The file hashes
below identify exactly what was inspected; source presence is not runtime
acceptance. No LBE database or training corpus was opened or copied.

| Historical capability | Read-only implementation evidence (SHA-256) | Classification and BirdEye boundary |
|---|---|---|
| Workspace Identity | `lbe_guard_inspector/workspace_identity.py` — `ddc7e6f0a5a93adf783505724b90de390b68a7b555d775cbfccc9f7b3d696248` | EXISTS in the indexed LBE source. Resolves a target under exactly one configured root and scopes guards to that project. BirdEye has a separate workspace identity owner; identifiers are not interchangeable. Preserve LBE's scoped governance role. |
| Project Profiler | `lbe_guard_inspector/project_profiler.py` — `e6ad418b48c549288da9616be75a0a3bd03ff162b4c9734fa27098c95208b384` | EXISTS, deliberately narrow and read-only: hashes four approved marker paths and derives project/guard-pack signals. It is not a full project inventory or source index. |
| Guard Selector | `lbe_guard_inspector/guard_catalog.py` — `fbb373c11c7bedcca0608a7ec85ac8db2977fb189ad5d38242b1b9855ad949cd` | EXISTS as an LBE allowlisted catalog: profile signals choose optional guards; insufficient profiles get no optional guards. Keep guard selection in LBE; do not add a BirdEye guard engine. |
| Rule Gatekeeper | `lbe_guard_inspector/rule_gatekeeper.py` — `fd4029b84dc4f466dcc4bdbd8af103bbbd304605639fa908c21fa1528c5edc45` | EXISTS with a narrow write path. `apply_proposal` is intentionally read-only; `apply_approved_proposal` requires a matching APPROVED decision/hash, an injected LBE authorization checker, revalidation, exact-diff match, and activation validation. This describes the inspected LBE candidate; it does not establish the current BirdEye clone's all-execution dispatch or general rule-registry writes. Preserve the existing clone lifecycle; do not add another guard. |
| Investigation Planner | `lbe_guard_inspector/investigation_planner.py` — `f7228e74c6eeba8eea66c33635fde14c054c3f728c0cb1b85392b89ee4a30bff` | EXISTS as bounded, non-executing expansion from verified current-workspace seeds. It neither creates verdicts nor promotes indexed knowledge to current truth. |
| Capability Registry | `lbe_guard_inspector/runtime/installed_capability_registry.py` — `186b8deb07751d03feb9ebcb852a4217e209e8cb00297620ca6b14421169f304` | EXISTS as LBE integration metadata; it does not execute discovered integrations or store plaintext credentials. Host-provided factories feed the existing registration/ToolRegistry/R6C-R6E path. Do not merge it with BirdEye's source declarations or create a competing registry. |
| Project Snapshots | `lbe_guard_inspector/project_snapshots.py` — `b0b7bb0acfca2d69ded14f17ad384c85d439cd8ff8fbb8f32e87dec92dd9564c` | EXISTS for historical project-profile signals and comparisons only; explicitly not a replacement for the current filesystem profile. Preserve its owner and state boundary. |
| Evidence Service | `lbe_guard_inspector/evidence_service.py` — `6ea0f5d99dd521c1f02276a27796ee4eff1d2dfeb1fea177fca8e0fd21a7cca5` | EXISTS and can accept the existing BirdEye search callback with freshness verification; local LBE search is the fallback. It builds typed current/indexed evidence packages and excludes backup/archive/generated/vendor classes. BirdEye EYES remains the index owner; no second index. |
| Context Assembly | `lbe_guard_inspector/runtime/context_assembly.py` — `00f708819167fdc9e9181c356fb4d8f70c4c582bc53dab5427728cb746e79211` | EXISTS as a deterministic context composer. Caller context precedes indexed references; current hashes suppress stale references. In the inspected `LBERequestController`, the initial provider request contains profile, approved guard IDs, and assembled references, but no explicit current-evidence field. Verify the complete runtime path before claiming current evidence or durable memory reaches interpretation. |
| Operational History | `lbe_guard_inspector/memory/operational_history.py` — `1e603d0716adecd7caaa3013ba2fbb475fc24db8ae1f597a6185fba262784c0e` | EXISTS as the inspected LBE candidate's session/turn/item/event history, correlating provider and tool-call IDs with receipts and terminal outcomes. Preserve original LBE history ownership and BirdEye clone's existing receipt lifecycle; do not merge ledgers or create parallel writers. |
| Memory Promoter | `lbe_guard_inspector/memory/promoter.py` — `7c8f25c47c62c96a06dc1c76a3146cffe1b24b19d0c3f179ed1fa24b94f1969d` | EXISTS with explicit source, workspace, task, rule, hash/commit/message, authority, and validation metadata. Assistant reasoning/compaction and unvalidated interpretive claims remain unverified; user instructions are not silently promoted to verified facts. |
| Source Invalidation | `lbe_guard_inspector/memory/context.py` — `9182c00f9f6a87f40f37fe67b741721aafa74eedfb996735d337430697551714` | EXISTS for source-path containment and hash-based staleness plus checkpoint identity/root/source-prefix/branch/head checks. It is complementary to, not a replacement for, EYES freshness and invalidation. |
| Telemetry and Evaluation | `lbe_guard_inspector/guard_runner.py` — `9336245d2573d68ff18b8e81ca112cc83abf51dc1492d9a4b5bef97a70a644c8`; `lbe_guard_inspector/guard_inspector.py` — `5f51db2cd13a5bdf4a978c0ca63e06bcf02b41d97682f0e2293dca6e3b6784ea` | PARTIAL. The source describes an evidence → registered guard → execution → independent inspection → evaluation path; operational events also carry provider/receipt identifiers. A dedicated telemetry/metrics subsystem was not located in the inspected snapshot. No live evaluation or telemetry acceptance is established. |
| Audit Controller | `audit_controller.py` — `7a6f87724c5fb8d37ed4f59f716ceb51015e4d63a92f4ba7a843b1cebc28fbfc` | EXISTS as the LBE registered deterministic-rule runner/report owner. Static inspection found `RULES_DIR.mkdir(...)` at import time; do not import or execute it before the Stage 0C boundary is independently verified. BirdEye must not add a duplicate audit controller. |

**Governance knowledge and historical data.** LBE memory models distinguish
workspace facts, task constraints, decisions, failure patterns, validation
results, checkpoints, preferences, and historical observations; statuses
include verified, unverified, stale, contradicted, and superseded, with source
and authority provenance. The user confirms (2026-12-07) that trained
governance/reference knowledge exists in the Local LBE Agent Wall and is
available through an existing LBE tool. This owner confirmation supersedes
any implication that the knowledge itself is absent; do not retrain or
recreate it. The earlier static search did not locate the original filtered
corpus, which remains a provenance/content-inspection gap, not evidence that
the owner's tool is unavailable.

**Central integration path, traced read-only (7 December 2026).** Keep the
distinct LBE entry points separate:

- In `pyproject.toml`, the `lbe` console entry point targets
  `product_entry:main`; `lbe-guard-inspector-evidence` targets the separate
  `lbe_guard_inspector.server:main`. Root `server.py` is packaged as a module,
  not a listed console entry point. Its optional `/reasoning/run` route is
  provider-config dependent and delegates to `LBERequestController`; this
  source does not establish that it is the active deployed server.
- The canonical `lbe` provider-turn path runs through
  `GovernedProviderTurnRuntime` → `GovernedAgentGateway` →
  `SessionMemoryRuntimeBridge.run_reasoning` → the registered reasoning
  controller. The turn supplies `problem` and `max_results`, but no
  `reference_context`. The bridge forwards whatever context it receives and
  does not itself call `memory.context.rehydrate_context`. The reasoning
  controller can still retrieve evidence independently: `LBERequestController`
  uses `EvidenceService` to assemble indexed-reference and current-workspace
  evidence, then passes that in `ReasoningRequest.reference_context` to
  provider planning.
- `EvidenceService` supports an injected BirdEye `indexed_search` callback,
  but the inspected default controller composition does not inject one. Its
  default retrieval uses LBE's `agent.search_workspace` over configured
  `KnowledgeRoot` entries. Separately, `memory.context.rehydrate_context`
  builds verified facts, active constraints, recent failures, checkpoints,
  and workspace state; no call from the inspected `run_reasoning` path puts
  that durable-memory packet into the provider request.
- The existing BirdEye MCP adapter is a stdio subprocess integration selected
  by its configured server/Python paths (including generated `mcp.json`
  values); it is not defined by a fixed HTTP port. `product_entry.py` has an
  explicit governed `lbe tool` route for `mcp.birdeye.*`, but the inspected
  ordinary provider-turn construction does not show that MCP capability being
  dynamically registered in its provider-visible tool set. The actual
  deployed MCP configuration and runtime invocation were not inspected.

A historical shared-root observation reported `gpt-knowledge` enabled/indexed
(263 files hashed, none unresolved). This is superseded by the 2026-12-20
retirement decision and is not a current or accepted retrieval source. The same
historical snapshot also reported
`mini--agents-memory-tool-v6-integration` enabled (2,908 indexed; 2,841
hashed; 67 unresolved/size-limited and one unreadable). These are registry
counts, not proof that the files are the owner's filtered training corpus or
that LBE consumes them. The original corpus contents and configured LBE
roots remain uninspected. `search_workspace` also opens/initializes local
SQLite state and writes last-search state, so its declared READ class is not
proof that invoking it is side-effect-free.

**Dated local-checkout runtime cross-check.** The two `clean_verify*`
checkouts are separate evidence from the indexed snapshot above; their
entrypoints and interfaces must not be merged by inference. Static inspection
of `clean_verify3` shows `product_entry._turn` constructing a
`GovernedCodingTurnRuntime`, `GovernedAgentGateway`, and
`PersistentTurnControl` over session operational history. The controller
derives its mode from persisted permission/runtime policy and workspace
identity, builds provider guidance from that mode and the registered tool
specifications, and routes provider tool calls through the registered
orchestrator. `DENY` is for an explicitly forbidden operation;
`ESCALATE` covers absent delegated capability, scope/intent conflict, or
unauthorized destructive/policy changes; `ALLOW` means the active mode
already delegates the requested capability. Write tools also pass a separate
owner-authority-package check before the normal orchestrator. Executed,
denied, and escalated operations return correlated receipts that are recorded
in the session/turn/item/event history. This source-level behavior is
context-sensitive and multi-outcome, not a binary-only blocker; it does not
prove host-level isolation or coverage of every deployed BirdEye route.

The same checkout's `runtime/agent_guidance.py` explicitly limits automatic
project-instruction loading to the root `AGENTS.md` (32 KiB maximum) and
combines it with the resolved doctrine and registered tool descriptions.
`EvidenceService` separately exposes indexed and current-workspace search
through governed capabilities. This inspected `build_agent_guidance` path
does not itself retrieve the owner-confirmed trained governance/reference
corpus, and the checkout's source does not establish that the existing
owner-confirmed knowledge tool is configured or injected into each provider
turn. This is a route/provenance gap in the inspected candidate, not evidence
that the owner's tool or corpus does not exist. Reconcile the actual tool,
corpus provenance, retrieval contract, and consuming runtime as one integrated
system. This source-candidate finding does not authorize replacing or
reconstructing the existing clone.

The user-supplied `M:\server.py` has SHA-256
`e2a1c6b79ed7aa263e5170fb54c6ff439e7e2d9015970c15e98cf693255eb324`, exactly
matching `server.py` in both local candidate checkouts. It exposes GET
`/health`, `/roots`, `/status` and POST `/inspect`, `/search`,
`/guard-inspector/callback`, `/guard-inspector/module-registry`; the optional
`/reasoning/run` route is enabled only when a reasoning provider configuration
is supplied. The service starts a `ThreadingHTTPServer`; `server_host` is
restricted to `127.0.0.1` or `localhost`, and `server_port` defaults to 8765
(both are read from configuration). The owner confirms that agents use this
service through its configured port to audit workspaces. This is an actual
agent-facing local audit/retrieval service, not merely an endpoint
specification. The fixed inspector routes and optional reasoning controller
provide read-only inspection surfaces, while `/trace`, `/apply`, `/validate`,
and `/propose` are rejected. The supplied `server.py` does not itself route
arbitrary provider tool calls through the product runtime's
`GovernedAgentGateway` or `GovernedToolOrchestrator`; its audit-service role
must be preserved, but it does not alone establish the universal
pre-execution boundary for every consequential action. The attached server
does not identify the agent-side caller/configuration; the owner's
confirmation establishes its use, while deployment and side-effect behavior
remain separate evidence questions.

The tagged `runtime/mode_controller.py` belongs to the broader LBE product
runtime: it resolves coding, audit, or investigation mode from task intent,
permission, and runtime policy, then derives allowed behaviors and
capabilities. `server.py` does not import that module directly; keep the
mode-resolution path distinct from the HTTP audit-service contract rather
than assuming they are one endpoint implementation.

The inspected `docs/AGENT_EVALUATIONS_README.md` identifies two
cross-workspace transcripts as historical reference only (including a
negative “prose as proof” example), not LBE proof artifacts; the reasoning
roadmap says foundation-model training is out of scope. Neither changes the
user-confirmed existence of the existing trained knowledge/tool. Keep source
revision, filtering, and active-root provenance distinguishable from that
owner confirmation.

Keep LBE's project/session memory and operational history within the LBE
product and its ownership boundary. BirdEye consumes guard outcomes through
existing interfaces; it does not import or merge LBE history into BirdEye
Memory/EYES or execution receipts. Keep each system's records under its
existing owner and avoid dual writers.
BirdEye's inspected `memory_src/memory/api.py`
(`03e4a6471b16b55530a9a9e9ce84dd61d8d926de7ae1f069b50ebb3ffab916f7`)
returns evidence/derived candidates with provenance and authority guidance,
but does not decide the agent's next action; `memory_src/memory/durable.py`
(`ad647bfa896d51295fff6bc3597ac0b8dbcb05f19ec1ca0ab61ea9659fde8d2b`)
keeps derived memory separate from canonical evidence. The formats and
authority models differ, so define a lossless, provenance-preserving import
before transfer; do not blindly merge database files or create another
memory, training, or indexing authority. Current
runtime/controller/policy and correlated receipts outrank stale documents and
historical observations. Apply a rule only when its
authority, project/workspace, task, action, and phase are relevant; retain
contradictory, superseded, and unrelated items as labeled evidence rather
than silently turning them into active policy or broad prohibitions.

**Current finding, not a new gate.** Source establishes a retrieval-to-provider
path through `EvidenceService` and `LBERequestController`, and separately an
explicit governed BirdEye MCP tool path. It does not establish that one active
server combines the owner's trained corpus, BirdEye MCP retrieval, durable
session-memory packet, and provider turn. The canonical provider turn does
not pass caller-supplied context or the durable-memory packet, although its
controller can perform its own configured-root retrieval. The default
controller composition does not inject BirdEye search, and the active MCP
configuration/call registration remain unobserved. BirdEye root-registry
counts and historical memory results are not runtime proof. Do not equate
these source-level distinctions with absence of the owner-confirmed
capability, and do not retrain, recreate, or replace it.

Candidate guards are checked against the LBE catalog and deterministic
planner; `GuardRunner` executes registered rules, obtains independent
inspection evidence, and `GuardInspector` evaluates it. Explanation receives
current and validation evidence. Proposal generation and decision recording
are read-only; a separate narrow `apply_approved_proposal` write path exists
but is not proven available in the active runtime. Preserve LET-129/LET-98 as
existing issue references and reconcile their acceptance wording with the
existing clone's universal-governance responsibility; older issue wording
does not authorize replacing the lifecycle with a separate guard or partial
port.

No source transfer, database copy, source import, test run, or source
execution occurred during the 7 December Stage 0B evidence update. That
historical statement remains accurate. The current owner direction is to
preserve the complete LBE CLI feature/tool set through BirdEye's existing
clone and govern all execution through it. Stage 0C remains open for source
execution and application testing until clone parity, all-execution dispatch,
and isolation evidence are reconciled.

#### 3.1.9 Complete BirdEye LBE CLI clone (owner-confirmed target)

BirdEye remains master for task/workflow and execution orchestration. It
must contain the complete feature and tool set of the LBE CLI through its
existing independent BirdEye-owned clone. LBE governance applies to every
execution; exact registered workspace identity bounds workspace-targeted
operations and supplies the workspace/intent match for indexing, but does
not limit governance to registered paths. An unmatched or ambiguous intent
does not trigger indexing and cannot bypass governance.

All implementation changes are restricted to cloned BirdEye items inside
the authorized Test workspace. Do not modify the original LBE CLI, the
separate PC indexer project, or operational BirdEye source. Do not replace
the clone with an external product call, partial port, or new guard. The
agent-facing LBE audit service remains distinct from clone authorization and
execution; an audit response is not an execution receipt. Full feature/tool
parity and source-to-runtime dispatch remain unverified until independently
reconciled and accepted.

**Reconciliation scope**

- Inventory every feature and tool exposed by the LBE CLI and compare it
  with the BirdEye-owned clone. Identify the clone's source/version,
  configuration, dispatch path, and complete runtime/dependency requirements.
  Candidate LBE source is reference evidence, not proof of clone completeness.
- Reconcile all BirdEye execution routes through the clone. Registered
  workspace identity determines workspace scope and the indexing trigger;
  no execution path is exempt from LBE governance.
- Keep the agent-facing LBE workspace-audit service available through its
  existing configured endpoint. It remains a distinct workspace-audit
  interface; discover configuration through its existing owner and do not
  hardcode a port.
- Preserve the clone's complete LBE CLI feature/tool set, governance behavior,
  and current owned state. Make changes only to the BirdEye clone; do not
  modify the original LBE CLI, add a partial port, or create a parallel copy.
- Keep original LBE history and BirdEye clone receipts under their existing
  owners. Do not merge ledgers, introduce dual writers, or create a competing
  governance service.

**Known source and dependency gaps**

#### Local candidate-checkout reconciliation (7 December 2026)

Read-only inspection found two LBE candidate checkouts under the old
BirdEye source tree:

| Candidate | Branch / HEAD | Tracked paths | Worktree status |
|---|---|---:|---|
| `R:\home\ubuntu\birdeye-control\state\clean_verify2` | `main` / `03310cde34caa29377c6a124b5d7deae2c7806db` (6 October 2026) | 483 | One Git status entry; not clean |
| `R:\home\ubuntu\birdeye-control\state\clean_verify3` | `main` / `eb86e8e3cfce1aabef8d000d4ef30676a8938213` (6 October 2026) | 483 | One Git status entry; not clean |

Both trees have matching SHA-256 values across 15 sampled governance,
context, memory, and execution files. Ten of those values match the separately
recorded indexed-source evidence; five do not:
`runtime/installed_capability_registry.py`, `evidence_service.py`,
`runtime/context_assembly.py`, `memory/operational_history.py`, and
`memory/context.py`. Thus the candidates corroborate part of the indexed
source, while also proving that the indexed snapshot and local candidate
revision are not interchangeable. The selected-file sample is not a
whole-tree comparison or an authority decision.

Each root `MANIFEST.json` describes only an “LBE Phase 1 Typed Contracts”
package at `0.1.0` and enumerates 18 files; it is not the manifest for the
483-path repository. The root `pyproject.toml` identifies distribution
`lbe-guard-inspector` version `2.0.3`, Python `>=3.11`, and a limited direct
dependency declaration (`jsonschema==4.23.0`, with optional `pytest==8.3.5`).
The root README describes a portable governance kit and explicitly says it
is not exclusive host enforcement unless every mutation-capable route is
forced through the controller or disabled. Both directories also contain
environment/cache/state folders alongside tracked source; do not treat them
as clean migration payloads.

The lifecycle and runtime documents describe a cooperating flow: agent
reasoning, LBE-owned context and authorization, governed capability
execution, receipts/evidence, continuation, deterministic completion, and
persistent history. The runtime-vision document describes multiple
policy-selected responses (advisory, warning, justification, strict block),
not a binary-only classifier. R6D/R6E documents contain historical PASS
records bounded to their stated revisions and evidence. These records
support the architectural model but do not prove the current candidate
runtime, the complete trained guidance corpus, or BirdEye deployment.

No candidate source, runtime state, dependency, or data was copied,
installed, imported, tested, or executed. Git ownership checks were handled
with command-scoped configuration only; global Git configuration was not
changed. Candidate provenance, dirty entries, and relation to the owner's
authoritative LBE product remain unresolved; the candidates are not selected
as BirdEye payloads.

The inspected indexed LBE snapshot is not a complete verified source
checkout: it reports 2,908 indexed files, 67 unresolved size-limited files,
and one unreadable file, with inconsistent start/completion dates. The
original filtered guidance corpus, full memory stores, clean source revision,
complete dependency closure, and active entry point have not been verified.
BirdEye's root-registry counts do not prove corpus identity or active use.
Reconcile product identity, deployed interfaces, and active retrieval
behavior from the authoritative LBE product and owner-confirmed tools; do not
treat missing access as evidence that the product/data does not exist.

**Read-only dependency register (candidate evidence, not a closed product
identity or dependency lock):**

| Dependency area | Evidence currently recorded | Still required before integration |
|---|---|---|
| Python/build/runtime packages | Candidate `pyproject.toml` declares Python `>=3.11`, `setuptools>=75`, and runtime `jsonschema==4.23.0`. | Identify the owner-authorized deployed CLI product and its complete transitive/platform-specific closure; declared minimum versions do not prove the active runtime or compatibility. |
| Tests | Candidate metadata declares optional `pytest==8.3.5`. | Identify the authoritative LBE verification suite and its scope; do not execute it until the applicable execution boundary is independently verified. |
| Runtime entry points | Candidate metadata declares `lbe_guard_inspector.product_entry:main` and `lbe_guard_inspector.server:main`. | Reconcile their source revision, callers, configuration, and deployed roles; distinguish the CLI guard from the agent-facing workspace-audit service. |
| First-party code and packaged assets | The source map identifies LBE packages, schemas, SQL, rule definitions, runtime assets, and Cline worker assets. | Identify the complete deployed product and its owner/version; the candidate inventory is not an authoritative integration payload. |
| Task guidance and trained knowledge | The owner confirms the guidance exists and is exposed by an LBE tool. | Verify that the authoritative CLI uses the existing complete guidance and retrieval path; do not transfer, retrain, rewrite, or partially select it. |
| Memory and operational history | The source map records session/turn/item/event history and provenance-bearing memory promotion. | Confirm the LBE-owned data remains accessible through the existing product interface; do not import or merge LBE history into BirdEye. |
| BirdEye service interfaces | Read-only tracing records a candidate governed `lbe tool` stdio path and configured-root evidence retrieval; default controller composition does not inject BirdEye search. | Reconcile complete LBE CLI feature/tool parity, all-execution dispatch, schemas, owners, and deployed caller path. These are candidate integration contracts, not proof of runtime availability or permission. |

**Additional read-only source evidence (7 December 2026).** The registered
BirdEye root `birdeye-source` resolves to
`/mnt/birdeye-restore-20261126/opt/birdeye-mcp`; its identity reports no Git
repository and `runtime_active: unverified`. A live read of
`source-tool-catalog.json` returned SHA-256
`44ce31f0870b1df9328f452d0b8b41b190aa14d5d8a6ce556a1acca62eb447c0`.
The `workspace_run` entry declares the private BirdEye MCP request itself to
be the execution authority and explicitly says no secondary capability gate
is required. This conflicts with the current owner direction that the
complete BirdEye LBE clone governs all execution. Reconcile the existing
dispatch implementation against this requirement; do not treat the catalog
alone as proof either way or add a wrapper.

**Ordered execution gates**

1. **0A — Resolve ownership:** record BirdEye's master role, the clone's
   complete LBE CLI feature/tool set and all-execution lifecycle, the distinct
   audit-service role, and existing ownership of BirdEye and original LBE
   evidence.
2. **0B — Reconcile existing dispatch:** inventory clone parity, trace
   registration and target resolution, and verify clone invocation/outcomes
   across all execution routes. Mark unknowns explicitly; do not select or
   build a replacement implementation.
3. **0C — Verify readiness:** reconcile all-execution clone dispatch and
   independently verify filesystem, process, network, credential, and
   environment boundaries before source execution or app tests.
4. **Stage 1 — Preserve the existing lifecycle:** continue only through the
   already-owned dispatch path. Do not create a separate
   product integration, guard, or receipt system.
5. **Stage 2 — Verify behavior:** when authorized, validate clone outcomes
   for all execution, workspace scope, dynamic
   guidance/retrieval, receipts, and observable effects within the verified
   boundary.
6. **Promotion:** retain owner-controlled acceptance and transfer. Changes to
   the original LBE project or BirdEye clone follow their respective existing
   owner processes.

No source transfer, installation, test, execution, or promotion occurred
during this read-only planning work. The product/interface, route coverage,
and Test isolation remain unverified.

#### 3.1.10 Clean migration from the old BirdEye source

The live old source is mounted at `R:\home\ubuntu\birdeye-control`.
`Letterblack_BirdEye/` is a development checkout, not the live Oracle engine,
and must not be launched or promoted as the new engine. The source inventory
must distinguish the live Oracle coordinator, development source, local
runtime state, and excluded private/generated artifacts.

**Preserve for migration reconciliation:**

- Oracle coordinator and API source that defines the live MCP endpoint.
- Machine and workspace contracts needed for MAIN/MINI routing.
- MCP schemas and implementation modules for the existing supported tools.
- EYES/indexing client, Oracle projection, receipt, Memory, Skills,
  workspace, browser, desktop, machine, transport, and Control Center source.
- Development documentation and tests needed to preserve behavior.
- LBE source, knowledge, and memory; BirdEye uses the owner-approved complete
  LBE product through its existing interface rather than staging a copy.

**Exclude from staged implementation:**

- All `loop_*` tools, loop MCP entrypoints, loop registries, and loop state.
- Private authentication files and bearer/central tokens.
- Live databases, OAuth state, Memory compatibility databases, generated
  vector indexes, browser databases, checkpoints, locks, logs, archives,
  caches, backups, and unrelated retired state.
- Machine-local credentials, SSH material, bridge configuration, browser
  profiles, sessions, cookies, generated images, and node packages that are
  not declared source dependencies.
- The old live engine tree itself as a running service or as a directly
  staged replacement. Rebuild the new workspace from reconciled source plus
  declared dependencies.

Staging will be a lossless inventory and sanitized source copy only after
0A–0C pass. It must map every staged file to origin, revision/hash, purpose,
classification, dependency, and owner. Untracked files in the development
checkout are candidates only; they are not implicit source authority.

### 3.2 Dependency-ordered redevelopment plan

This is an ordered plan, not authorization to begin tool redevelopment.
Complete Stages 0A, 0B, and 0C first; no individual tool changes or migration
until governance, ownership, contracts, and the execution boundary are
established.

| Order | Tool/component work | Exit evidence |
|---|---|---|
| P0 — Clone parity, dispatch, and deployment reconciliation | Inventory complete LBE CLI feature/tool parity; reconcile all-execution clone dispatch and lifecycle; match the pinned BirdEye commit to the deployed Oracle revision; reconcile source schemas and current client exposure. | Clone caller graph, feature/tool inventory, schemas, and live listings reconciled; every execution route is governed and workspace scope remains exact. |
| P1 — shared contracts | Establish canonical workspace/machine identity, source registration, authorization context, error states, event/receipt schema, and shared dependency graph using existing owners. | No competing registry, evidence ledger, agent, or database; clear owner for each state transition. |
| P2 — Oracle/EYES ingestion | Verify receiver validation, durable acknowledgements, dedup/replay, partial batch handling, deletion semantics, checkpoint ownership, and canonical fold. | Isolated add/edit/delete/replay/interruption cases reconcile with actual EYES projections and receipts. |
| P3 — BirdEye-owned intent-triggered indexing | Only after P2, recover the existing BirdEye-owned indexing capability and its invocation contract. A matching LBE intent triggers that capability only for the exact registered workspace ID; bind the run and its recorded outcome to both the workspace ID and originating intent ID. Run the existing job on the workspace-owning PC, transfer only authorized incremental content over the existing authenticated BirdEye transport to its existing receiver, validate integrity and correlation, and record receiver acknowledgement through current owners. Reuse existing BirdEye transport; FTP/SFTP is optional transport only, never the trigger. Bound CPU/concurrency, batch size, and transfer rate; defer or pause on low battery, thermal pressure, or foreground load, checkpoint, and resume only through the existing governed job/resume path. The separate PC indexer is excluded. Add no polling service, heartbeat, indexer, controller, or transfer queue. | Positive and denied effects, exact-scope trigger, correlated LBE outcome evidence, bounded resource use, pause/resume without duplicate ingestion, no false ack, and no secret or out-of-scope content in isolated fixtures. The BirdEye sender/receiver contract and runtime acceptance remain unverified until the authorized end-to-end test passes. |
| P4 — Workspace/search, Memory, Skills, and knowledge | Recover each owner implementation and source authority; fix shared retrieval/provenance defects before adding per-domain behavior. | Scoped retrieval, freshness, history continuity, and skill-bundle integrity verified against canonical owners. |
| P5 — MCP and machine adapters | Use the recovered source IDs/schemas as a baseline; reconcile live listings and caller tiers; retain the existing Oracle/MAIN/MINI adapters and reject unapproved duplicate authorities. | Actual client listing, permitted and denied calls, disconnect behavior, and no silent rerouting. |
| P6 — verification, evidence, and maintenance surfaces | Reuse the existing evidence store and Control Center APIs for status, repair, and acceptance views. | Independent observed effects, start/commit reconciliation, bounded recovery, regression, and owner-controlled release. |

### 3.3 Shared dependency and failure map

```text
Every execution         → BirdEye LBE clone authorization/execution/receipt lifecycle
Registered workspace ID → exact scope for workspace operations and intent-triggered indexing
Unmatched workspace intent → no indexing trigger; no governance bypass
Canonical catalog and typed capability contracts
        ↓ route through
Machine/workspace identity and existing adapters
        ↓ scoped source changes
Existing BirdEye-owned indexing capability → its verified receiver/acknowledgement → EYES canonical fold
        ↓
Workspace / Memory / Skills retrieval
        ↓
Existing MCP and Control Center consumers
        └── Existing Cline execution/result handoff (contract unresolved)
        ↓
Canonical evidence, independent verification, owner acceptance
```

BirdEye remains the master execution orchestrator. Its complete LBE CLI
clone governs all execution. Workspace registration defines workspace scope
only. The separate PC indexer is excluded from BirdEye; the agent-facing LBE
audit service remains a distinct workspace-audit interface.

Oracle storage, acknowledgements, checkpoints, and EYES projections have one
owner each. MAIN and MINI remain independent consumers; a disconnected PC
must not block or silently impersonate the other. An unavailable or uncertain
receiver state is `pending`/`unknown` until reconciled, not success. Browser,
SSH, WireGuard, GPT Tunnel, and application adapters remain distinct
transport or runtime capabilities; their source presence does not authorize
activation, a second authority, or external exposure.

## 4. Mandatory per-tool contract
Complete this record for every actual tool before modifying it. Reuse existing contract schema and catalog where present.

| Field | Required definition |
|---|---|
| Identity | Actual name, stable capability ID, source path, owner, version, interface and consumers |
| Purpose | Problem, required features, supported and explicitly excluded operations |
| Target | Machine/workspace scope, dynamic discovery, dependency and source ownership |
| Input | Typed schema, required/optional fields, validation, examples, limits and sensitive fields |
| Output | Typed result, actual effects, errors, evidence/receipt, partial and unknown outcomes |
| Exposure | Default, conditional discovery, internal only, admin-only or unavailable; justification |
| Authorization | Existing clone policy references for all execution, workspace-scope checks where applicable, invocation outcomes, and deny semantics |
| Behaviour | Preconditions, side effects, timeout, cancellation, concurrency, idempotency, retry/reconciliation |
| Failure | Disconnected targets, missing resources, stale state, partial commits, rollback or recovery |
| Dependencies | Shared primitives/services, version requirements, compatibility and impact |
| Defects | Reproduction, severity, cause, evidence, affected users and proposed disposition |
| Acceptance | Positive, negative, failure, recovery, portability, integration and regression fixtures |
| Lifecycle | Migration compatibility, deprecation, replacement, rollback and owner approval |

No option is added simply because it might be useful. Record concrete need and impact across adjacent tools. Reuse or extend the owner implementation if appropriate; separate tools only when boundaries and semantics genuinely differ.

## 5. Exposure and execution model
Exposure is not authorization. Expose a minimal bootstrap discovery surface as supported by clients; use capability discovery to identify task-specific tools and dependencies, then expose or route only permitted capabilities through existing interfaces. Evaluate client support for dynamic tool-list refresh; if unsupported, use an existing compatible dispatch path or explicitly document the limitation, never a policy bypass. Internal ingestion, maintenance and privileged operations remain restricted to appropriate roles. Unavailable tools must not silently forward elsewhere or masquerade as usable. Maintain exact counts for registered, internal, externally listed, conditionally discoverable, permitted, denied and unavailable tools per client/scope/version; reconcile counts with actual MCP listing and invocation evidence. A listed schema is not evidence of successful execution.

Invocation flow: resolve capability and target → validate typed inputs and preconditions → route every execution through the complete BirdEye LBE clone lifecycle → apply exact registered workspace scope for workspace-bound operations → record start/commit using existing owners → observe effects → return structured disposition and evidence. Handle uncertain commit by reconciliation before retry. Avoid duplicate actions through operation identity/idempotency where applicable. Tool results distinguish failure, denied, partial, unavailable and unverified; never report guessed success. No secrets in logs or indexes.

## 6. Audit and redevelopment procedure
1. Recover authoritative implementations, project revision, history and existing tool schemas. Compare source declarations, live catalog and actual behaviour; label missing or stale evidence. Inventory all tools and map dependencies before coding.
2. Establish shared governance/exposure/error/evidence rules and complete contract records. Prioritize critical issues across the entire system: boundary bypass, corruption, duplicate effects, false completion, unavailable services and incorrect routing. Reproduce and fix foundational/shared defects before dependent tools; preserve owner architecture.
3. For each tool, record observed baseline, intended behaviour, feature gaps, test fixtures and impact. Decide adopt, repair, enhance, consolidate, deprecate or genuinely add. Do not delete legacy features without migration/compatibility evidence and authority.
4. Implement the smallest justified change in the verified isolated Test environment. Retain existing valid functionality and use dynamic configuration rather than hardcoded machine paths, ports or branches.
5. Run mandatory contract tests and independent acceptance; diagnose failures, authorized repair and retest. Record disposition of unresolved external prerequisites. Do not move a critical failing dependency into the next development stage.
6. Release a tool to the permitted exposure class only after its tests, dependencies and governance pass. Verify actual client listing, invocation and denials, not just registration. Track version and migration/rollback path.

## 7. System-wide verification matrix
| Test area | Required observable result |
|---|---|
| Schema and feature completeness | All declared operations have real effects and typed results; malformed inputs fail safely |
| Security and isolation | Authorized calls succeed; forbidden paths, process, network and credentials denied without side effects |
| Machine independence | MAIN/MINI failure or disconnect does not silently reroute or destabilize Oracle/other consumer |
| Durability and concurrency | Duplicate/replayed requests, interrupted writes, stale revisions and conflicting jobs handled without corruption |
| Recovery | Timeout, cancellation, restart, reattach and uncertain completion reconcile with durable evidence |
| Indexing | User-added roots only; incremental journal/outbox, authenticated ingestion, canonical projection, deletes and dedup |
| Skill/memory retrieval | Source authority, freshness, hashes, locking and history continuity observable |
| Exposure | Actual client lists and permitted calls match policy; denied/unavailable tools cannot be invoked indirectly |
| Portability | Relocated package and dynamically discovered environment work without hardcoded machine assumptions |
| Regression | Existing supported behaviour preserved; independent final effects after last edit |

Maintain a tool-by-tool issue and acceptance register within existing project/evidence systems. Each failed check must yield diagnosis and authorized repair/retest or evidenced external prerequisite. Include evidence pointers and exact observed version; unit tests or startup alone are insufficient.

## 8. Development sequence and stage gates
| Stage | Deliverable / gate |
|---|---|
| 0A Universal governance | Reconcile the universal execution contract with BirdEye master ownership and the complete LBE CLI feature/tool set governing all execution; define decision rights, hard boundaries, acceptance, autonomy, continuity, evidence, skill provenance, independent evaluation, and domain freedom. |
| 0B Tool architecture | Recover actual implementations/catalog; inventory every real tool and non-tool component; record defects, ownership, shared dependencies, failure states, exposure, and dependency order. Do not begin tool redevelopment. |
| 0C Environment and enforcement readiness | Reconcile all-execution clone dispatch, workspace registration scope, and Test filesystem/process/network/credential/environment isolation. The existing read-only preflight is one report, not this acceptance. |
| 1 Pre-migration preparation | Only after 0A–0C, baseline services/storage/dependencies and prepare a recoverable staging target. Do not transfer or activate production data. |
| 2 Tool-by-tool redevelopment | Repair only source-backed defects in dependency order, inside verified Test; preserve existing interfaces and regressions. |
| 3 Connectivity and integration | Validate the actual Oracle/EYES flow, MCP clients, adapters, Control Center, and independent MAIN/MINI failure handling. |
| 4 Migration and activation | Owner-approved, evidence-backed data transfer and controlled activation with rollback. No early migration. |
| 5 Legacy deactivation and cleanup | Retire only confirmed obsolete services after acceptance; retain rollback evidence until owner closure. |

Preserve the old working installation and rollback evidence. Inventory
scheduled tasks, autorun/restart scripts, mounts, relays, persistent nodes,
ports, and firewall rules during Stage 1; remove only evidenced obsolete
components under authority during Stage 5. Do not allow unnecessary terminal
windows or flicker as a side effect of background maintenance. The Control
Center should present real configuration, controls, and status for
project/workspace, plans, Git, agents, indexing, audit, MCP/services, runtime,
and connections, using existing LetterBlack UI guidance; not simulated
dashboards or duplicate registries.

## 9. Build and manifest integration
The existing manifest declares `build.py` as the single entry point, and it
currently performs only the read-only Stage 0 preflight using `verify.py`.
Preserve that behavior while Stages 0A/0B are being consolidated; do not
repeat preflight instead of architecture work or add a competing runner.
After 0A–0C pass and implementation is authorized, extend this same entry
point for deterministic dependencies, construction, functional and boundary
tests, evidence, and release packaging. Record all tool contracts and
generated paths in the manifest, including hidden files; do not publish
secrets. A mandatory failure blocks release, and no simulated result counts.

## 10. Current evidence, limitations and source references
Uploaded master specification §§2–6 defines capability families, EYES ownership, independent machine boundaries and build requirements. Uploaded `AGENTS.md` requires actual LBE/A1 and Test isolation prior to source execution. Manifest reports `runtime_enforcement: unverified` and `release: not_created`; its implementation label does not override the owner's report of an existing BirdEye clone. Read-only recovery establishes the canonical repository revision and committed MCP declarations; it does not establish deployment parity, live availability, tool functionality, skills locking or the project Plan folder's live write authority. Available connector descriptions include explicitly unavailable Oracle capabilities; these are inventory leads, not runtime test outcomes. Deployment/source reconciliation, permissions, and functional acceptance remain pending. No operational modifications are authorized by this draft.

The latest read-only preflight passed manifest integrity for 114 entries
(49 files and 65 directories): 114/114 have all six required metadata
fields, 48/48 declared file SHA-256 hashes match, and there are zero
undeclared, missing, type-mismatched, or unsafe-link paths. The manifest's
own hash is intentionally omitted. The preflight remains `BLOCKED`; its
independent gate results are recorded in `Plan/BIRDEYE_IMPLEMENTATION.md`.
It did not test any operational BirdEye tools.
Static review of the recovered indexing client and the pinned canonical
BirdEye source identifies the contract gaps and tool inventory in §§3.1 and
3.1.4. The Oracle receiver/fold's live configuration, deployed revision,
per-client listings and output/permission contracts remain unreconciled; no
separate source-tool catalog was found. The user-confirmed LBE audit adapter
is still only a recovery lead, not evidence of its location or current
behavior. No operational modifications, source transfer, migration, or tool
execution are authorized by this draft.

References: `BIRDEYE_IMPLEMENTATION.md`, `AGENTS.md`,
`WORKSPACE_MANIFEST.json`, existing `Plan/BIRDEYE_IMPLEMENTATION.md`,
`Plan/BIRDEYE_LBE_AUDIT_RECOVERY.md`,
`documentation/CAPABILITIES.md`, `documentation/ARCHITECTURE.md`, the
Letterblack Capability Ecosystem, companion Stage 0A contract, and
[`Motion Craft, Perceptual Science, and Evidence-First Governance for the BirdEye Pilot`](Motion%20Craft%2C%20Perceptual%20Science%2C%20and%20Evidence-First%20Governance%20for%20the%20BirdEye%20Pilot.md).
The motion paper is user-supplied research, not independently validated
evidence or universal policy. Existing project references listed in the
manifest are recovery leads, not proof of implementation.

## 11. Live P-LET-3 dependency reconciliation (30 November 2026)

A read-only Linear API check found 53 issues attached to
[P-LET-3](https://linear.app/letterblack-gen/project/local-mcp-cloud-oracle-first-root-migration-and-birdeye-control-center-30906f30ba0c).
The issue state is planning metadata, not proof that an implementation or
acceptance gate has passed.

| Existing issue | Current status | Stage 0 implication |
|---|---|---|
| [LET-60](https://linear.app/letterblack-gen/issue/LET-60/machine-qualified-birdeye-root-registry-register-letterblack-main-pc) | In Progress | Preserve machine-qualified identity. Mount-triggered discovery may resolve identity/profile and paths only for already user-registered projects; it cannot add roots or authorize indexing. |
| [LET-73](https://linear.app/letterblack-gen/issue/LET-73/pattern-based-root-resolution-in-birdeye-agents-use-root-names-never) | In Progress | Resolve paths dynamically only within approved/registered roots; retain the deny-unregistered guard. |
| [LET-79](https://linear.app/letterblack-gen/issue/LET-79/birdeye-source-build-deployment-runtime-provenance-map) | In Progress | Recover Oracle-owned source, configuration, deployment and runtime provenance; prove central service independence from either PC. |
| [LET-26](https://linear.app/letterblack-gen/issue/LET-26/implement-full-local-mcp-root-outbox-and-incremental-oracle-ingestion) | In Progress | Recover existing source registry, outbox, receiver, acknowledgement and EYES-fold contracts; its issue body says acceptance is not yet verified. |
| [LET-77](https://linear.app/letterblack-gen/issue/LET-77/birdeye-project-ledger-plan-before-act-auto-logged-work-mandatory), [LET-80](https://linear.app/letterblack-gen/issue/LET-80/enforce-birdeye-component-discovery-and-reuse-before-create) | In Progress | Reuse the existing ledger and component discovery/reuse path; do not create a replacement registry or controller. |
| [LET-102](https://linear.app/letterblack-gen/issue/LET-102/birdeye-enforce-receipt-led-automatic-recovery-and-immediate-linear) | In Progress | Its description records an explicit implementation stop and handoff. Do not treat investigation as completion or resume implementation without renewed owner direction. |
| [LET-138](https://linear.app/letterblack-gen/issue/LET-138/birdeye-oauth-and-mcp-failures-must-return-actionable-diagnostics-and), [LET-139](https://linear.app/letterblack-gen/issue/LET-139/birdeye-live-audit-reconcile-zero-index-current-roots-and-oracle-tool) | Backlog | OAuth/MCP diagnostics and index/tool-exposure reconciliation remain open. LET-139's description records a dated PARTIAL audit, not a closed acceptance result. |
| [LET-33](https://linear.app/letterblack-gen/issue/LET-33/end-to-end-multi-machine-acceptance-and-negative-tests), [LET-74](https://linear.app/letterblack-gen/issue/LET-74/birdeye-agent-gate-no-raw-paths-prove-then-act-no-lazy-blocked), [LET-21](https://linear.app/letterblack-gen/issue/LET-21/harden-target-aware-execution-and-receipts) | Backlog | Multi-machine acceptance, server-side agent gating and target-aware receipts remain unaccepted. |

### Dated audit evidence and limits

The `LET-139` description records a 28 November audit: 29 configured roots
(4 CURRENT, 24 PARTIAL, 1 EXCLUDED); five current-authority roots reported
zero indexed files (`mini--access-browser-agent`, `mini--mcp-servers`,
`mini--agents-memory-tool-v6-integration`, `mini--brew`, and
`mini--skills`). It also reports 44 Oracle-facing tool definitions (26
advertised available, 18 unavailable), but provides no exact tool IDs.
Treat these as dated audit results only, not a current BirdEye tools/list
result or proof of source completeness. The reported EYES generation parity
does not establish that all roots are complete or fresh.

The same audit describes one allowed read-only `hostname` call and one
denied `pwd` request. That evidence is insufficient for the Stage 0C
filesystem, process/subprocess, network, and credential isolation tests.
The four boundaries remain unverified; any further probes require the
existing authorization path for registered workspaces and an approved
isolated test route.

### Existing issue linkage and required order

The API check found related issues outside P-LET-3: [LET-107](https://linear.app/letterblack-gen/issue/LET-107/birdeye-all-linear-tools-fail-with-utf-8-decode-error-0xff-at-byte-0)
is In Progress; [LET-108](https://linear.app/letterblack-gen/issue/LET-108/birdeye-tool-tiers-by-caller-trialquery-only-vs-full-workflow-enforced),
[LET-121](https://linear.app/letterblack-gen/issue/LET-121/birdeye-tooling-one-tool-per-capability-grouped-by-family-discovered-on-demand),
and [LET-129](https://linear.app/letterblack-gen/issue/LET-129/map-lbe-guard-architecture-to-birdeye-and-test-whether-the-policy)
are Backlog. None is attached to P-LET-3, although LET-139 explicitly
references LET-108. Reconcile linkage and dependency ownership on these
existing records; do not create another audit issue or infer that a
cross-project issue is completed.

Continue from the current Stage 0 checkpoint, without restarting it: recover the deployed Oracle MCP
configuration and OAuth/client-registration owner; recover the canonical
BirdEye tool catalog and compare it with a current per-client listing;
reconcile the existing Capability Index against actual IDs, schemas and
caller tiers; resolve the existing issue relationships; then, once existing
clone dispatch and Test isolation are proven, run the four authorized
boundary tests. No tool redevelopment, source transfer, or migration begins before those
gates pass.
