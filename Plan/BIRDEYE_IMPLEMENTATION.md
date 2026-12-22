# BirdEye Implementation Plan

**Historical planning document — superseded architecture statements are not current BirdEye requirements**

**Current architecture correction (2026-12-18):** BirdEye, original LBE, and
Brew are independent products. Reused LBE-derived capabilities are BirdEye-owned
native functionality; agents select relevant BirdEye tools independently.
Original LBE is not a required BirdEye runtime service, and no cross-product
controller is required. BirdEye's active workspace policy and real authorization
boundaries govern BirdEye execution. A preflight, ledger record, or LBE
inspection is not a universal execution prerequisite or proof of success.

The remainder preserves historical planning and evidence. Its older clone-as-
universal-authority, mandatory-preflight, Test-only editing, and Stage 0C
statements are superseded; do not treat them as current contracts or runtime
facts. Use the current [architecture contract](../docs/ARCHITECTURE_CONTRACT.md),
[governance routing](../docs/GOVERNANCE_RULE_ROUTING.md), and live source.

Stage 0A universal-governance and 0B tool-architecture planning remain
historical planning evidence. The 2026-12-20 owner instruction authorizes
evidence-led implementation in the canonical Oracle workspace; the older Stage
0C block is not a current execution gate. Apply live BirdEye governance and
verify each operation at its actual scope.

This is the evidence-based implementation plan requested for the supplied
architecture, indexing design, governance draft, and historical plans. It is
not recovered BirdEye source code, an LBE/A1 authorization, or proof of
runtime isolation.

## Authority and scope

- BirdEye owns task/workflow and execution orchestration and preserves the
  complete LBE CLI feature/tool set through its existing clone for all
  execution. Workspace registration defines workspace scope only. Current
  clone parity and dispatch remain unverified.
- Preserve the clone and the original LBE project's independent ownership;
  do not introduce a separate product call, another guard, or a new receipt
  system. Intent starts a work item but does not itself grant permission.
- Oracle provides shared ecosystem services; individual PCs own their local
  applications, configuration, workspaces, and execution environments.
- EYES is the established indexing and retrieval system. The Control Center
  is an existing management and observation surface, not a second execution
  engine.
- Source files remain authoritative; derived projections are rebuildable.
- Final transfer or integration is owner-controlled. This plan authorizes no
  production mutation, deployment, external network use, or credential use.
- Exclude all `loop_*` tools, the loop MCP server/registry, and persisted
  loop-routing state from the new workspace/migration. Retain any source and
  historical references only as audit evidence; do not alter existing loop
  data.
- The `Test` directory is the designated development location, but a folder
  and a policy declaration do not prove an enforced isolation boundary.

## Reconciled architecture and indexing requirements

1. Keep Workspace, Memory, and Skills as the existing EYES domains. GPT-Knowledge
   and its project-workspace projection are retired and are not retrieval sources,
   fallbacks, registries or runtime dependencies. Historical decisions are
   retrieved through the existing Project Memory service; working history comes
   from the existing agent-session index/logs, intent ledger, test reports and
   execution receipts. Do not create a replacement historical knowledge store,
   competing database, indexer, registry, agent or governance controller.
2. Workspace registration is project-based and explicitly user-controlled:
   users register individual project directories through the existing
   registration flow. Do not auto-register, scan drives, include parent or
   sibling roots, or hardcode workspace paths. Keep project-root registration
   distinct from task, MCP server, OAuth/client, machine, and capability
   registration. The PDFs identify `sources.json` as an existing PC
   source-scope mechanism; its current schema and connection to the UI/API
   must be recovered before implementation.
3. Preserve source ownership, source class, authority, machine scope,
   freshness, and acknowledgement state. Do not copy production registrations
   or source scopes into `Test`.
4. The documented ingestion path is a PC client sending checksummed batches
   to Oracle storage, followed by Oracle acknowledging and folding accepted
   batches into canonical EYES projections. The client alone is not proof that
   the Oracle receiver, acknowledgement, or projection-fold path is available.
5. Keep machine connectivity, indexing permission, configured path, resolved
   path, scan freshness, retrieval health, and execution health as separate
   facts. An unreadable or missing status is an error/unknown, not a fabricated
   healthy or empty state.
6. Any UI work must extend the existing authenticated Control Center and use
   its real APIs. No separate UI server, simulated status, or unverified
   operational claims are acceptable.
7. Historical reports and plans are leads, not current runtime truth. The
   canonical GitHub BirdEye source is now recovered read-only at commit
   `47a9c7f0829af9639750dd9c2eec7fe933dd9631`; `eye.py`,
   `oracle_index_sync.py`, `agent.py`, and `mcp_server.py` are source-backed
   at that revision. This does not prove that the commit is deployed on
   Oracle or MAIN/MINI. The external `memory.api` package, live
   `sources.json`, `cloud-data-manifest.json`, test tree, deployment
   configuration, and current per-client exposure remain unverified. No
   separate `source-tool-catalog.json` was found; schemas are embedded in
   source and adapters.
8. Preserve the existing Cline execution/result interface as an unresolved
   integration dependency. The owner-reported task-result file listed by
   `BIRDEYE_LBE_AUDIT_RECOVERY.md` is a recovery lead, not a recovered tool,
   interface schema, or public Cline API. Do not add a duplicate runner or
   gateway.

## Cross-document reconciliation

Current owner direction supersedes earlier path-limited or separate-product
descriptions in this plan: preserve the complete LBE CLI feature/tool set
through BirdEye's existing clone and govern all execution through it. Do not
add another guard or replace the clone lifecycle. Historical statements below
remain dated evidence, not the current design.

The existing Plan set and its source PDFs/skills have been reconciled without
merging the universal governance and tool-architecture documents. The
following distinctions resolve conflicts and identify remaining evidence
gaps; historical OCR and architecture claims are documentary evidence, not
current runtime verification.

## Continuous LBE lifecycle behavior

LBE intelligence must remain available throughout the agent lifecycle:
task initiation, investigation, reasoning, planning, pre-execution,
during-execution, post-execution, failure recovery and completion. Its
governance responsibility applies at consequential execution boundaries.
Agents may use the existing LBE interface dynamically to establish current
truth and identify applicable rules before acting.

This behavior is preventive rather than reactive: ordinary in-scope read-only
discovery and authorized work should continue without needless barriers,
protected boundaries and unknown authority remain fail-closed, and agents
retain independent reasoning and tool selection.

The BirdEye adapter is the read-only inspection and retrieval surface. The
embedded LBE package supplies broader guard, authorization, orchestration,
evidence and completion capabilities. Both sides must preserve their existing
authority roles: BirdEye supplies evidence and execution surfaces; LBE/A1
resolves authorization and completion. Historical memory and planning records
do not replace live runtime or current source evidence.

This is a lifecycle requirement, not authorization to add new tools,
services, agents, ledgers or duplicate governance infrastructure.

### Shared planning-memory reference

Historical BirdEye planning conversations and the implementation assessment
are available through the read-only shared-memory service:

- Service: `https://memory.letterblack.chatgpt.site/shared`
- Interface: JSON-RPC tools `query_history`, `search_memory`,
  `get_history_record`, and `trace_history`
- Access: open the complete owner-provided shared-memory link, which includes
  the access fragment; do not copy credentials or access fragments into source,
  configuration, logs, or planning documents
- Authority: historical transcript and context only; it is subordinate to live
  runtime evidence, current source, repository contracts, and indexed evidence
- Query intent: search for BirdEye plans, Stage 0A/0B/0C reconciliation,
  implementation gaps, source provenance, and recorded decisions

Do not treat shared-memory passages as implemented behavior or current owner
authorization. Record the workspace document or runtime evidence that actually
establishes the claim.

| Topic | Agreements across sources | Conflict, outdated assumption, or gap | Consolidated requirement and stage |
|---|---|---|---|
| Governance authority | Current owner direction is BirdEye master plus its existing independent clone, which must contain the complete LBE CLI feature/tool set and govern all execution. Workspace registration defines workspace scope only. | The current clone's source-to-runtime route and feature parity are not yet evidenced. | 0A records universal governance; 0B inventories clone parity and routes; 0C verifies enforcement and isolation before source execution. |
| Oracle and machine ownership | `Birdeye_architecture.pdf`, `ARCHITECTURE_CONTRACT.md`, and the implementation/indexing plans preserve Oracle as the sole central BirdEye provider and MAIN/MINI as independent consumers/local execution owners. | The pinned source contains local and cloud execution profiles plus stdio/HTTP/loop entrypoints; the active Oracle deployment revision and whether these are transports or separate authorities are not verified. | Preserve Oracle-only authority as settled. Reconcile existing source/deployment topology without introducing or removing a gateway or machine-specific duplicate capability. |
| Cline execution/result interface | `BIRDEYE_LBE_AUDIT_RECOVERY.md` identifies an owner-reported Cline task-result file as an existing recovery lead. | The file contents, actual caller, invocation/result schemas, and runtime behavior are not recovered. Cline sign-in guidance in the UI skill is a separate matter and does not establish an execution API. | Preserve the dependency for 0B; recover its current owner/contract through the existing authorized route, then integrate only through that interface after 0C. Do not invent a runner, gateway, provider or login flow. |
| Authorized jobs vs project roots | Architecture sources allow ordinary in-scope work within an authorized job and do not require manual registration for read-only retrieval. | Project-root registration was sometimes conflated with task registration or generic automatic indexing. | Ordinary in-scope actions default to `ALLOW` within the authorized job; protected boundaries and scope expansion remain gated. A user separately registers each project directory. 0A/0B define this; Stage 2 implements it after 0C. |
| Project registration and paths | `BIRDEYE_CONSOLIDATED_CODEX_INSTRUCTIONS.md`, the pre-migration plan, the indexing sources, and the current user requirement support user-controlled project scope and dynamically resolved paths. | An assistant suggestion in `plans.pdf` to catalog everything conflicts with the user's correction in that conversation. The current schema/UI path is not recovered. | The corrected auto-catalog suggestion is superseded. No drive-wide scan, automatic root discovery, hardcoded workspace path, parent/sibling expansion, or copied production root list. Resolve paths dynamically only after explicit registration. Recover and reuse the existing registration flow and root/source registry; no new registry. 0B now, implementation after 0C. |
| BirdEye indexing scope | Workspace, Memory and Skills are the existing EYES domains. The separate PC indexer remains outside BirdEye scope. GPT-Knowledge is retired and not separately registered or queried. | The older cross-machine intent-triggered index job, sender/receiver, acknowledgement, fold and freshness contracts remain historical/unverified; do not infer that they are active requirements. | Preserve the existing EYES, Project Memory and session-source owners. Do not re-enable retired sources, add a new knowledge repository, or alter excluded workspace domains merely to make canonical repository documents searchable; use the existing workspace inspection route for those files. |
| MCP inventory and caller access | Historical source evidence: the 28 November PDF records a 44/26/18 listing. The pinned canonical source declares 37 base definitions; standard HTTP adds five loop tools and cloud HTTP adds one internal ingestion tool. Exact source IDs and schemas are recorded in the companion tool-architecture document. | All `loop_*` tools, loop-specific entrypoints, and routing state are excluded from the new workspace/migration. Source counts are not current live availability, caller permission, or deployment identity; LET-108 tiers remain unresolved. | Treat source counts as revision/profile-specific historical evidence. Reconcile retained candidates with current per-client listings and LBE/A1 decisions in 0B; invoke nothing while 0C is blocked. |
| Historical adjacent knowledge host (provenance only) | Earlier source inspection distinguished GPT-Knowledge from BirdEye EYES and LBE/A1. | The separate private LBE_Birdeye_MCP repository described a letterblack-mcp-server that scans knowledge_ingest/; no BirdEye integration or LBE/A1 boundary was established. This is not a current dependency. | Keep this historical evidence only. Do not adopt its automatic knowledge scanning, raw CUA routes, or any GPT-Knowledge retrieval path. |
| Creative governance | Universal governance preserves Creative Director judgment; the existing LBE clone governs all execution. The supplied Motion Craft research is domain-specific input. | The canonical `BirdEye_Creative_Governance_Plan_2026-11-15.docx` was recovered read-only from `D:\indexing\Governence_Tools_system\index` (SHA-256 `1F4C1A5A2265379A5FD919BBC90B54FE7433141B7A04414075EDED934DBDCDF1`). It identifies itself as a discussion draft and proposed roadmap, not an implemented or runtime-verified capability; its five-second timing example is illustrative. No active Motion-specific skill/evaluator/pilot was found in the reviewed packages. | Preserve human creative authority. Use approved artwork and motion intent for any future pilot; distinguish deterministic technical checks, specialist recommendations, and subjective approval. Keep the Image Generation Engine separately owned. |
| Letterblack UI branding | The package README and skills provide UI/workbench guidance and reference assets. | They do not establish an MCP service, current BirdEye tool, authority, or permission to add a capability. | Apply only to a later change of the existing Control Center, after its source/API is recovered; do not turn workbench suggestions into BirdEye tools or infrastructure. |
| Build and migration sequence | The implementation specification asks for one eventual build entry point and owner-controlled integration. | `Test/build.py` currently performs read-only Stage 0 preflight; it does not assemble or accept a functional BirdEye release. | Keep 0C preflight separate from the later complete build/test/package. No tool redevelopment before 0A/0B reconciliation and 0C evidence; no migration until those gates and owner approval. |

## Source-to-requirement evidence map

| Requirement | Evidence available | Finding and boundary |
|---|---|---|
| BirdEye LBE clone authorization and receipt lifecycle | LBE CLI source/capability candidate and the existing BirdEye clone | The candidate does not prove the BirdEye clone's complete feature/tool parity, all-execution dispatch, or OS-level enforcement. Implementation scope is the clone only; do not modify the original LBE CLI. |
| Separate PC indexer | Historical notes elsewhere in this plan refer to an external PC indexer project | Explicitly excluded from BirdEye features, evidence, dependencies, and migration. Do not inspect further, reuse, port, or modify it. BirdEye-owned indexing contracts remain unverified. |
| Machine registration and execution adapters | User-tagged `O:\machines.json` | Read-only schema inspection found `mini` and `main` machine records, but JSON parsing fails with an unexpected end under `machines` (reported at line 21). Values were not copied and the file was not modified. No SSH/VPN changes were made. Registration metadata is not an execution adapter or isolation boundary. |
| BirdEye core, Memory, Skills, MCP, and Control Center | Pinned canonical repository `Letterblack0306/Letterblack_BirdEye` at `47a9c7f0829af9639750dd9c2eec7fe933dd9631`, plus the architecture/indexing PDFs and the local capability plugin | Static source for core MCP definitions, EYES configuration, browser relay adapters, machine SSH and Control Center is recovered. `mcp_server.py` imports external `memory.api` from `BIRDEYE_MEMORY_ROOT` (default `C:\MCP Local\Memory`) and resolves Skills from `C:\MCP Local\Skills\curated`; both roots are absent on this PC. `G:\Dev\MCP\Memory` is also absent. The local LBE project has tracked, project-scoped SQLite session/workspace memory, but it is not the external BirdEye Memory service. The capability plugin lists its own skills; it is not evidence of BirdEye runtime registration. Deployment identity and live listings remain unverified. |
| Browser/transport architecture references | Pinned OpenAI Node/Python browser-driver docs, Playwright Interactive skill, Codex App Server transport source, and installed Codex CLI/VS Code extension metadata | Evidence distinguishes local Playwright QA, application-supplied browser drivers, Codex Chrome-plugin tab control, CUA, and App Server transport. The local CLI is 0.169.0 and extension is 26.51120.50957; static bundle/help inspection only. No plugin runtime, browser contents, or BirdEye route was exercised. The Playwright skill's sandbox-disabled requirement conflicts with Test governance; Codex remote-control endpoints/auth are not a BirdEye or WireGuard implementation. See companion §3.1.5. |
| Local CUA reference sample | User-supplied `D:\Developement\_Brwoser_agent\openai-cua-sample-app-main` | Read-only inspection found separate Playwright/`exec_js` and PyAutoGUI/`exec_py` backends, not one mixed-surface capability. The local directory has no Git metadata. The reviewed source exposes no LBE/A1 authorization hook or Windows UI Automation tree, and the README says it has no OS sandbox or production action-review controls. It is a comparison reference only; no install, run, test, API call or code transfer occurred. See companion §3.1.6. |
| Browser Agent source and relay boundary | Corrected active `D:\Developement\_Brwoser_agent\Browser_Agent\AGENTS.md` status marker, pinned BirdEye browser modules, and historical `_backup\Browser_Agent_20261122_pre-ide` source | The pinned BirdEye source implements `browser_action` through `browser_mcp.py` → `browser_tool.py` → the local relay at `127.0.0.1:7726`; its 21 October acceptance notes are historical, not current runtime proof. The separate active Browser_Agent folder remains a status marker; its dated backup is dirty and historical. The pinned MCP source describes BirdEye itself as the `workspace_run` execution authority; it does not establish whether workspace paths use the existing clone. Nothing was restored or executed. See companion §3.1.6. |
| Existing Cline execution/result dependency | `Plan/BIRDEYE_LBE_AUDIT_RECOVERY.md` owner-reported source list | Names `birdeye-cline-task-result.md`; the task result and interface contract were not recovered. Preserve as an existing integration issue, not a tool ID or authorization to add a parallel runner. |
| Historical GPT-Knowledge MCP host investigation (retired; provenance only) | Earlier read-only inspection of O:\birdeye-control\server-mcp.js, O:\api\mcp.js, and upstream Letterblack0306/GPT-Knowledge. | The historical wrapper/package divergence and credential-registry path were documented; registry contents and credentials were not accessed. No current tool listing or authorized session was established. | No operational use. Do not restore, invoke, register, or use this host as a retrieval fallback. Preserve the recorded hashes and observations only as historical provenance. |
| Historical GPT-Knowledge MCP source analysis (retired; provenance only) | Earlier upstream api/mcp.js, local O:\api\mcp.js, and archived VM package inspection. | The handlers exposed knowledge/project operations separate from EYES and LBE/A1; deployment and OAuth relationships were unresolved. | No operational dependency. Do not copy, run, adopt, or replace the retired route. |
| Pre-migration operational readiness | `Plan/BirdEye_Pre_Migration_Readiness_Plan.md` | Records source, adapter, environment, and cutover prerequisites. Its claim that an existing audit adapter exists is a discovery lead; it does not identify or verify the adapter. Operational drive, service, network, and migration actions are outside this Stage 0 scope. |
| Single build and release entry point | Current `Test` manifest and file inventory | `Test\build.py` exists as a read-only Stage 0 preflight, not as the requested implementation/build/release pipeline. Stage 0 helper tests exist but have not been run; no BirdEye functional suite is available to assemble. |
| Isolated execution and verification | `Test\policy.json`, `Test\verify.py`, and current directory inventory | The policy says enforcement is unverified. The verifier checks structure and hashes only; it does not enforce runtime boundaries or certify acceptance. |
| Stage 0A/0B architecture and LBE preservation | `Plan/01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md`, `Plan/02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md` §3.1.8, LET-129, and LET-98 | Universal governance and tool-architecture plans are recorded. The dated Stage 0B addendum maps 14 source-backed LBE capabilities and separates code presence from runtime acceptance. The user confirms trained governance/reference knowledge exists in Local LBE Agent Wall and is exposed through an existing LBE tool. Source tracing distinguishes the optional packaged root `server.py` from the canonical `lbe` console path: the ordinary provider turn supplies no caller `reference_context` or durable-memory packet, while `LBERequestController` can retrieve configured-root evidence; BirdEye MCP appears in the explicit governed `lbe tool` stdio path, and the default controller composition does not inject BirdEye search. This is not proof the owner-confirmed capability is absent. A historical shared-root observation reported `gpt-knowledge` enabled/indexed and the LBE source root partially unresolved. That observation is superseded by the 2026-12-20 retirement decision and is not evidence of a current or accepted retrieval source. The actual deployed MCP configuration and runtime invocation remain unobserved; no port is assumed. The earlier static corpus search did not locate the original filtered corpus, but that is not evidence of absence or a reason to retrain. No data transfer or source execution occurred. Canonical BirdEye authority, deployed-source reconciliation, external dependencies, and owner decisions remain open; motion research is unverified domain input. |

## Historical PC indexer notes — excluded from BirdEye scope

The following archived analysis concerns a separate PC indexer project. It is
retained only as historical record and is not BirdEye capability evidence,
implementation guidance, or a migration dependency. Per owner direction, do
not inspect that project further, reuse or transfer its code/configuration, or
modify it. BirdEye's own indexing implementation and contracts remain to be
reconciled independently.

The historical notes recorded that the recovered `O:\birdeye-control\indexing\README.md` describes a PC-side
worker using the existing Oracle O-drive mapping. `sources.json` is described
as the PC indexing scope; the README says there is no separate transfer
service, local index database, or local queue. Oracle acknowledges completed
batches and alone folds them into EYES. The README also describes a Windows
Task Scheduler check, but the task definition was not recovered.

Static reading of `O:\birdeye-control\indexing\client.py` confirms these
implementation details: it validates the Oracle marker and machine host,
resolves only the supported `USERPROFILE`/`MCP_LOCAL_ROOT` source
placeholders, excludes source/storage overlap, walks scoped files, writes
checksummed `.ready` batches to shared storage, waits up to 60 seconds for an
acknowledgement file, and updates checkpoints/status after the receiver
responds. It checks reparse-point attributes and validates a file's size and
timestamps before and after a read.

Source-visible gaps to resolve before any redevelopment:

- The CLI has a hardcoded default Oracle root. The universal no-hardcoding
  contract requires dynamic configuration without losing compatibility.
- The client compares size, mtime, and ctime against the checkpoint before
  reading content. A same-metadata content replacement could be missed;
  reproduce this only with an isolated fixture later.
- The acknowledgement is read from the batch-named file, but the client only
  checks its `ok` field; the receiver contract and receipt-to-payload binding
  are unavailable.
- File bytes are base64-encoded into batches without a visible content
  sensitivity/secret filter. Actual source exclusions and classification
  values were not inspected.
- Reparse points are checked, but hard-link count is not. This conflicts with
  the supplied manifest policy if hard links are prohibited.
- No LBE/A1 authorization call is visible in the reviewed client. The
  scheduler, wrapper, and actual invocation identity are unknown.
- The client writes locks, batches, status, and checkpoints directly to the
  shared Oracle mount. The receiver/fold, concurrent writer behavior, and
  outage/replay semantics were not recovered or tested.

These are source-based defects or hypotheses, not observed runtime failures.
Do not run the client: it can mutate shared Oracle storage. The next recovery
action is the receiver/acknowledgement/fold contract, followed by isolated
tests after 0C. The exact client hash and provenance are listed below.

## Read-only source provenance

These hashes identify inspected artifacts only; they do not authorize copying
or execution. Values from registries, credentials, runtime receipts, logs, and
operational source scopes were not included here.

| Artifact | Size | SHA-256 | Assessment |
|---|---:|---|---|
| `O:\birdeye-control\indexing\client.py` | 12,809 bytes | `48c8b562972e100374aa68e88eaf16bd67c762c222ac90d4c9b3d274da287f15` | Existing indexing client; not executed. |
| `O:\birdeye-control\indexing\README.md` | 1,228 bytes | `a99ca8eaa0046fbf776685245d6b0ab75fbb08dc26293e4be345eafd9e4a0962` | Client/registry contract. |
| `O:\birdeye-control\indexing\sources.json` | 16,154 bytes | `20bf52ad23e8cf63497323a075db894dfc3826d91b1198000390dc202d7a8e37` | Production registry; inspected structurally only, not copied. |
| `O:\birdeye-control\machines.json` | 402 bytes | `95f4835315e80ba50bcb8fdbdd77c7302861d99b554f24f2f4608448ae541d7e` | Two machine-registration records; metadata only. |
| `O:\birdeye-control\birdseye_fleet_audit.py` and `O:\birdseye_fleet_audit.py` | 9,837 bytes each | `5d6d36affe695969f0f13eed760a1e553000bafabf418e9a891641629bb79e97` | Identical fleet audit snapshots; not an LBE/A1 guard and not executed. |
| Current `O:\birdeye-control\server-mcp.js` | 1,839 bytes | `79bc51120ba2353131d8695d6816b5cb2eaf784754a6f65fce1588a0cc428427` | Not established as the authoritative BirdEye MCP implementation. |
| Current `O:\birdeye-control\package.json` | 623 bytes | `2536bd8a0655fc159a17f2f689872be8560fa41c29bb6e30b12c35c7ece9044c` | Identifies an adjacent `gpt-knowledge-static` package and its build/test scripts; not a BirdEye tool catalog. |
| `O:\gpt-mcp-vm.tar.gz` | 19,876 bytes | `464e2176885bc90abc4381fa71a4ab31d533283dd3387cb13f1b5248c5b5e062` | Inspected without extraction or execution. |
| Archived `server-mcp.js` | 1,706 bytes | `0efaef41ee42378684854c8fb56d3589fe3fe600e49e1589c83aa8445835bdc1` | Differs from current server. |
| Archived `api/mcp.js` | 17,198 bytes | `e055dcaaba136398f4d415458c130e3e2d1f965a9447a42efaed9cd0b2ba9232` | GPT-Knowledge MCP, not BirdEye core. |
| Archived `package.json` | 622 bytes | `fceba5adc1b00db81d9f06c2db56360f77e976434527056f89b47058fc5a2627` | Differs from current package metadata. |
| Current and archived `package-lock.json` | 56,283 bytes | `2c82d329c7419ce36e4dfedd6c46b0b8e6a3a0eec26e7ccc179407391554339d` | Same lockfile hash; does not establish source authority. |

### Pinned canonical BirdEye repository snapshot

The public repository README identifies
`Letterblack0306/Letterblack_BirdEye` as the canonical repository. `main`
resolved to commit `47a9c7f0829af9639750dd9c2eec7fe933dd9631` dated
27 October 2026. These are Git object IDs from the pinned tree, not
locally computed SHA-256 digests. Source was read remotely only; nothing was
copied into `Test`, and no source, test, operational configuration,
registration value or credential was executed/read beyond the public
committed files listed.

| Pinned source path | Git object ID | Recovery result |
|---|---|---|
| `README.md` | `cfe6c289758e123d4e164c084331eadf2ea4cc6b` | Names this as the canonical BirdEye repository and gives the repository evidence hierarchy. |
| `ARCHITECTURE_CONTRACT.md` | `e477e995c628557adf39fe6e663b15dec6464597` | States Oracle-only canonical MCP ownership; MAIN/MINI are independent consumers. |
| `mcp_server.py` | `66a0e68ea0d5acd87d997dc4030db7033277caa5` | Base tool schemas, registry and dispatch; 37 source declarations. |
| `eye.py` | `e1e3aa776b0f39bc6ac4671dd134ccb07583c81e` | EYES config merge; contains fixed shared-indexing path. |
| `agent.py` | `9e7b10f05d0b1de080de5c2f39bd8a3f117a6f99` | Shared workspace/search/index handlers imported by the MCP server. |
| `oracle_index_sync.py` | `eb967074a226e6b0837e526e763e844577c75c85` | Oracle ingestion adapter; source operations and live receiver contract still require reconciliation. |
| `browser_mcp.py` | `dbd2824e94884df3a1060fc6ac771712f2f77c51` | Existing `browser_action` adapter into BirdEye workspace execution/receipts. |
| `browser_tool.py` | `603c0157bd940dab319138379fb35640f0950d39` | Local relay client; configured endpoint and installed relay state remain unverified. |
| `linear_gateway.py` | `cac3c8712a4cf92f5dd3bd7b13537f70154754e3` | Six Linear tool schemas; Windows DPAPI credential and explicit write policy. |
| `http_mcp_server.py` | `21aca800e0767520ab51779e91e101eb82ff8f8f` | Historical loopback Streamable HTTP transport; its loop-tool declarations are excluded from migration. |
| `loop_mcp_server.py` | `5d3720c0cb9dca25ac5e7c6a0fb585038aec3669` | Historical source evidence only; loop registry tools and duplicate generic execution definitions are excluded from the new workspace. |
| `loop_registry.py` | `f9d8d649709b5ee24f40c7e51eb9ede593b99abc` | Historical thread-routing registry only; do not migrate it or its persisted state. |
| `workspace_bridge.py` | `e7a5d9e2b5d0a5ea79b624d110b7426d8d2ad37b` | Shared execution/diagnostic path; LBE/A1 and isolation are not runtime-proven. |
| `workspace_bridge_server.py` | `6fe85d218ab74110d188e568c8b8b0caf2e26388` | Separate loopback, bearer-authenticated diagnostic REST interface; not an MCP tool. |
| `browser_relay/` | `87b5b984b6afde8daa11f9774cef6edd5d8f2bd0` | Existing relay/extension tree; documentation claims October acceptance but live installation/receipts were not inspected. |

The archive contained five regular-file members and no unsafe path/link
members in the inspection performed. It was not extracted. Runtime data
directories were inventoried only by metadata; acknowledgement, checkpoint,
lock, status, and result contents were not read.
The current adjacent MCP wrapper imports `./api/mcp.js`, but that module is
absent from the reviewed `O:\birdeye-control` root. Its `/health` and `/mcp`
HTTP routes do not establish any current BirdEye capability IDs. The six
method names in the archive remain historical GPT-Knowledge evidence only.

Inside `Test`, `source/indexing/sources.json` is an empty 20-byte registry
(`6c3b9f0390341dfd18635526c002291b374ba88078d4f87034c71c820e21474e`).
It is not a recovered implementation. `Test\build.py` is only a read-only
readiness preflight, and `Test\tests\test_stage0.py` covers that preflight's
helpers; neither is BirdEye implementation or functional acceptance evidence.

### Installed LBE candidate inspection

The selected Python installation contains distribution
`lbe-guard-inspector` 2.0.3. Its `direct_url.json` records a `file` URL but
no VCS commit, so the package's source authority and relationship to the
active LBE/A1 installation are not established. The URL itself was not
printed or followed. The package was read statically only; it was not
imported, invoked, copied, or tested.

Static inspection found:

- `runtime/authorization_resolver.py` returns `DENY` for explicitly
  forbidden operations and `ESCALATE` when the capability is not delegated
  or scope/approval conditions are unmet.
- `runtime/tool_orchestration.py` checks tool registration and arguments,
  resolves authorization, and calls the registered handler only after an
  `ALLOW` verdict. This is an in-process tool boundary, not an operating
  system sandbox.
- `runtime/governed_coding.py` contains workspace-relative path checks and
  governed file handlers, but also contains subprocess execution. Those
  application-level checks do not prove direct filesystem, process, network,
  or credential isolation.
- `RuleGatekeeper.apply_approved_proposal` requires an approved decision and
  an injected authorization checker before writing a profile; it is a
  narrow mutation path, not proof of the complete LBE/A1 boundary.
- `request_controller.py` describes and implements read-only planning and
  deterministic inspection. That path does not verify broader runtime
  enforcement.

Therefore this package is a concrete candidate for provenance resolution,
not verified LBE/A1 enforcement. The previously declined `O:\api` source
location remains out of scope.

| Installed artifact | Size | SHA-256 | Assessment |
|---|---:|---|---|
| `lbe_guard_inspector/guard_inspector.py` | 14,307 bytes | `5f51db2cd13a5bdf4a978c0ca63e06bcf02b41d97682f0e2293dca6e3b6784ea` | Evidence-bound verdict inspection; not an OS boundary. |
| `lbe_guard_inspector/guard_runner.py` | 15,286 bytes | `9336245d2573d68ff18b8e81ca112cc83abf51dc1492d9a4b5bef97a70a644c8` | Runs registered deterministic inspection; inspect-mode settings do not prove global isolation. |
| `lbe_guard_inspector/rule_gatekeeper.py` | 25,678 bytes | `fd4029b84dc4f466dcc4bdbd8af103bbbd304605639fa908c21fa1528c5edc45` | Proposal gates and narrow authorized profile application. |
| `lbe_guard_inspector/invocation_adapter.py` | 10,163 bytes | `1fa5a0d0c6e09607708600fc5ff23d6aa0975fa0e0359b002a725adcfc7d7cdd` | Invocation adaptation; not evidence of OS enforcement. |
| `lbe_guard_inspector/product_entry.py` | 47,533 bytes | `0523b1857d910ccfafce76bf66d675ae5c07510d1c6405e6076b722b3f67963c` | Installed CLI entry point; not invoked. |
| `lbe_guard_inspector/request_controller.py` | 18,044 bytes | `28cefcb47e9da6559a2be3590b60ff22628988c778af1b83152058aba1d1512d` | LBE request planning and inspection controller. |
| `lbe_guard_inspector/runtime/authorization_resolver.py` | 4,728 bytes | `03c59f78a922c933429926021f336b8553d2f87b9d633b06283944f46e4d1f09` | In-process capability authorization decisions. |
| `lbe_guard_inspector/runtime/tool_orchestration.py` | 27,461 bytes | `bd5f7d8d1d0f07c45ebbcc70de4fa5c19b41e110acf13408d0f7420e1dac0472` | Registered-tool authorization and dispatch boundary. |
| `lbe_guard_inspector/runtime/governed_coding.py` | 54,708 bytes | `2afae1786b703febdd45142262ba106754a012caf8305b226c92237dcdac7388` | Workspace mutation/process handlers; not an OS sandbox. |
| Installed `audit_controller.py` | 28,311 bytes | `7a6f87724c5fb8d37ed4f59f716ceb51015e4d63a92f4ba7a843b1cebc28fbfc` | Deterministic registered-rule runner. |

### Latest read-only Stage 0 preflight and manifest reconciliation

The 7 December 2026 `python build.py` run exited with code 2 and reported
`overall: BLOCKED`. It reported `side_effects: none`; no operational BirdEye
tool was invoked, no boundary was probed, and no source transfer, network
operation, or credential use was performed.

**Cause of exit code 2.** Read-only inspection of `build.py` shows that its
status aggregator returns `BLOCKED` when any readiness check is neither
`PASS` nor `WARN`; `main()` returns 2 unless the aggregate is
`STAGE0_READY`. A check marked `FAIL` instead produces `FAILED`. The
`test_unverified_gate_blocks_stage0_readiness` test encodes this distinction,
but tests were not run during this investigation. Thus, the observed result
is the preflight's intentional readiness classification, not a crash or a
failed attempt to investigate. It leaves the existing 0C readiness status
unresolved; it does not stop authorized read-only 0A/0B discovery.

| Check | Result |
|---|---|
| Manifest integrity | PASS; required manifest paths, types, and hashes validate; one optional historical file is absent |
| Historical evidence | WARN; the absent `evidence/history/hygiene-20261028/runtime-map.json` remains recorded as optional historical evidence |
| Python runtime | PASS; interpreter 3.13, declared minimum 3.10 |
| Tool readiness | PARTIAL; `requirements.lock`, a separate source-tool catalog, recovered canonical schemas in Test, an installed inspector candidate, and the required tool/permission matrix remain unavailable |
| Required capabilities | UNVERIFIED; pinned upstream schemas are not in Test or reconciled with live per-client listings and LBE/A1 permissions |
| Permissions | UNVERIFIED; no verified least-privilege matrix or scoped test is available |
| Source recovery | PARTIAL; no named source files or local registry records are declared in Test, and deployment parity is unverified |
| LBE/A1 enforcement | UNVERIFIED; authority, A1 integration, runtime enforcement, and allowed/denied operation evidence are unavailable |
| Test workspace isolation | UNVERIFIED; filesystem, process, network, and credential boundaries have not been verified |
| Documentation alignment | PASS; policy and manifest statuses align |
| Automated verification | PARTIAL; the read-only preflight does not verify enforcement, isolation, or functional acceptance |

Host command presence (`python`, `git`, `curl`, `gh`) is not permission
evidence. The pinned upstream repository embeds tool schemas in source; a
separate JSON catalog was not found and must not be created as a duplicate.
The separate dated Linear audit record is summarized below; it does not
change the local preflight's scope or acceptance result.

An earlier completed manifest snapshot reported 114 entries (49 files and
65 directories), all six required metadata fields on every entry, 48 passing
declared file hashes, and zero undeclared, missing, type-changed, or unsafe
paths. Those counts and results are historical, not current. The owner-
confirmed `Test` directory is now declared. The missing historical file was
not fabricated or removed; its manifest entry retains the expected hash and
is explicitly optional historical evidence. Metadata completeness and
manifest integrity do not establish source authority, tool availability,
runtime enforcement, or isolation.

## Stage 0 and delivery sequence

| Stage | Responsibility | Current status and next concrete work |
|---|---|---|
| 0A — Universal governance | Define BirdEye master ownership and the complete LBE CLI feature/tool set governing all execution | PARTIAL. Owner direction is explicit; current source/dispatch evidence and applicable execution contracts remain to be reconciled. |
| 0B — Tool architecture | Inventory complete clone feature/tool parity, BirdEye routes, owners, and acceptance | PARTIAL. Companion §§3.1.8–3.1.9 preserve source-backed findings and the updated universal-governance requirement. The `workspace_run` catalog declaration does not establish whether every execution route uses the existing clone. Runtime status remains unverified. |
| 0C — Tools and enforcement readiness | Reconcile all-execution clone dispatch and Test isolation | BLOCKED for source execution and application testing. The dated audit does not prove filesystem, process, network, or credential isolation. |
| 1 — Pre-migration preparation | Baseline and prepare a recoverable staging target only after 0A–0C | NOT STARTED; no storage/service/network action is authorized here. |
| 2 — Tool-by-tool redevelopment | Repair source-backed defects in dependency order inside verified Test | BLOCKED until 0A–0C are accepted and actual tool identities/contracts are established. |
| 3 — Connectivity and integration | Validate the actual EYES/Oracle/MCP/adaptor workflows | NOT STARTED. |
| 4 — Migration and activation | Owner-controlled transfer and activation with rollback | NOT AUTHORIZED. |
| 5 — Legacy deactivation and cleanup | Retire only confirmed obsolete components after acceptance | NOT STARTED. |

Do not treat another preflight run as completion of 0A/0B, and do not begin
individual tool redevelopment or migration until the architecture and
responsibility boundaries are established and 0C passes.

## Live Linear reconciliation (30 November 2026)

A read-only API check found 53 issues attached to
[P-LET-3](https://linear.app/letterblack-gen/project/local-mcp-cloud-oracle-first-root-migration-and-birdeye-control-center-30906f30ba0c).
Relevant in-project statuses were: LET-26, LET-60, LET-73, LET-77, LET-79,
LET-80, and LET-102 In Progress; LET-33, LET-138, and LET-139 Backlog. The
status is planning metadata, not implementation acceptance. LET-102's
description records an explicit implementation stop and handoff; do not
resume it or treat it as complete based on its status alone.

The LET-139 description records a 28 November audit marked PARTIAL. It lists
29 configured roots, including five current-authority roots with zero
indexed files, and reports a 44/26/18 Oracle-facing tool snapshot. It also
records a successful read-only `hostname` call and a denied `pwd` request.
These are dated issue-body findings, not a current BirdEye tools/list
response, complete indexing proof, or isolation acceptance.

Related existing issues outside P-LET-3 are LET-107 (In Progress) and
LET-108, LET-121, and LET-129 (Backlog). LET-139 references LET-108, but
these issues are not attached to the project. Reconcile their existing
project/dependency ownership without creating a duplicate audit task.
Preserve project-by-project user registration: LET-60's mount-triggered
discovery may resolve machine identity/profile and paths for already
registered projects, but cannot auto-register roots or initiate drive-wide
indexing.

The remaining Stage 0 order is: inventory full LBE CLI feature/tool parity in
the BirdEye clone; recover the deployed Oracle MCP
configuration and OAuth/client-registration owner; reconcile the pinned
canonical source and its embedded schemas with a current per-client listing;
reconcile the existing Capability Index against actual IDs, schemas and
caller tiers; resolve the existing issue relationships; then, only after
all-execution clone dispatch and Test isolation are reconciled, run approved
filesystem, process/subprocess, network, and credential boundary tests. No
tool redevelopment or migration begins before 0A–0C are accepted. See the companion
[`02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md`](02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md)
for the issue-by-issue dependency map.

After the stage gates pass:

1. Inventory complete LBE CLI feature/tool parity in the existing BirdEye
   clone; reconcile its dispatch, request/outcome behavior, and receipt
   lifecycle for all execution. Keep the agent-facing audit service distinct
   from execution and receipts. Make changes only to cloned BirdEye items.
   Treat
   installed/source candidates only as provenance evidence; do not infer
   active behavior from candidate presence, documentation, ACLs, or a manifest.
   Verify outcomes only after the applicable execution boundary is established.
2. Reconcile the pinned canonical BirdEye source with the deployed Oracle
   revision and current EYES ingestion/acknowledgement, Memory, Skills, MCP,
   machine-adapter, and Control Center configuration. Recover any missing
   external dependencies through the authorized route. Record source and
   deployment provenance.
3. Trace actual interfaces, dependency declarations, runtime configuration,
   catalog entries, callers, and tests. Reuse existing owners; do not invent
   replacements for unavailable components.
4. Implement only evidence-backed defects from the dependency-ordered
   tool plan. Use safe fixtures to verify filesystem/process/network/
   credential boundaries, receipts, failure recovery, and regressions.
5. Extend the existing `Test\build.py` entry point for complete assembly,
   tests, evidence, and release packaging only after the actual boundary is
   verified. Never deploy or transfer automatically.
6. Leave final integration, BirdEye migration, and transfer to the owner.

## Release acceptance

The eventual build must verify functional effects and denials, not just
process exit codes. It must distinguish source verification, API verification,
runtime/browser verification, and user-outcome verification. Unknown evidence
remains unverified. Release packaging is not deployment or integration.

Latest read-only Stage 0 preflight (7 December 2026): overall **BLOCKED**,
exit code 2, with `side_effects: none`. Manifest integrity and
policy/manifest status alignment pass; the absent optional historical file is
a warning. Python 3.13 passes the declared 3.10 minimum. Tool readiness,
source recovery, and automated verification are partial; required
capabilities, clone feature/tool parity, all-execution dispatch, and Test isolation remain
unverified. The non-zero result reflects unresolved readiness gates, not
manifest failure. See the detailed check table above.

| Gate | Current status |
|---|---|
| Stage 0A governance architecture | PARTIAL; universal-governance target is recorded, but authoritative dispatch ownership and runtime evidence remain unresolved |
| Stage 0B tool architecture | PARTIAL; canonical repository and 37 base MCP declarations recovered read-only; current Oracle revision, per-client listings, permission tiers, receiver/fold and external Memory package remain unreconciled |
| Architecture and indexing source documents | PRESENT; reviewed locally |
| Authoritative implementation recovery | PARTIAL; canonical repository source is identified and recovered at a pinned commit, but deployed-source parity, external dependencies and live configuration are not established |
| Complete BirdEye LBE clone | UNVERIFIED; feature/tool parity, all-execution invocation, outcomes, and OS-boundary evidence are not reconciled |
| Enforced Test isolation | UNVERIFIED |
| Functional implementation | NOT STARTED |
| `build.py` | Read-only Stage 0C preflight present; complete build/release pipeline not implemented |
| Release candidate | NOT CREATED |
| Production integration | NOT AUTHORIZED |

Until complete clone parity, all-execution dispatch, and the Test boundary are reconciled,
source execution and application testing remain gated; continue authorized
read-only discovery and documentation work. Reconcile the pinned BirdEye
source with the deployed Oracle service. Record exact gaps without assuming
the clone or its guidance is absent and without inventing replacements.

### Local LBE/A1 discovery and test boundary (1 December 2026)

The local source candidate is
`C:\Agents-Memory-Tool-v6-integration` at HEAD
`c8d9bc1c7811118888704faee457d0610125aa1e`, branch `agent/cli-validation`,
with 299 dirty worktree entries; local `main` is at
`550088061241bb96af22c2c89b12f87573483735`. The current
`.lbe\governance\implementation-gates.json` snapshot has SHA-256
`87922528D5C9981D245763BA38D2E4200BE0DF28547017EC0A3362A82EEB5A12` and
declares an OPEN `LBE_OWNED_RUST_TUI_PRODUCT_SURFACE` slice with
`implementation_allowed=true`. This does not authorize BirdEye isolation
testing. The gate requires the primary main worktree and matching main head,
but the observed checkout is on another branch and dirty. Its active plan
path and configured intent-ledger path are absent; the existing ledger is at
a different path and does not register the active intent, and
`active_intent.index_revision` is a placeholder. The canonical
`C:\LBE-TUI-Lab\src` workspace is absent. No test command was run.

The installed `lbe-guard-inspector` 2.0.3 package records a direct source URL
under the absent `C:\MCP Local\Letterblack_BirdEye\LBE_Presistent_Agent_wall`.
`Get-Command lbe` resolves to an npm shim whose target under
`apps\lbe-ink\src\main.js` is absent. A separate Python console-script
entry point exists at
`C:\Users\prave\AppData\Local\Python\pythoncore-3.14-64\Scripts\lbe.exe`,
but is not on the resolved command path and was not invoked. The source
README and `run-tests.ps1` name `python -m pytest -q`, but that suite is not
a filesystem/process/network/credential isolation harness. A targeted
review of the current gate documents, scripts and tests found no dedicated
owner-authorized ISO-01..04 certification route. The gate's implementation
permission is scoped to the LBE TUI slice; no LBE product CLI or test suite
was run.

Source inspection supports application-level authorization and some scoped
path handling only. It does not prove that registered BirdEye paths route
through the existing clone or that execution is isolated from filesystem,
subprocess, network, credentials, or environment changes. Accordingly,
application execution was historically described as gated by Stage 0C; the 2026-12-20 owner instruction supersedes that hold for the authorized Oracle recovery, subject to live BirdEye governance. Continue the existing
dependency order across Oracle/EYES, workspace/search, Memory/Skills, MCP,
machine adapters, and evidence/verification; do not rebuild mature tools or
begin redevelopment until the owner reconciles the LBE source/runtime and
authorizes a controlled isolation test route.
