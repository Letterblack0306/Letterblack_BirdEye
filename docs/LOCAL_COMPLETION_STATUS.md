# BirdEye local completion status

## Current architecture addendum — 2026-12-18

The December 13 standing architectural decision cited from Project Memory
(record `2ad50b892a459b8cafc87447fb72c17027a8396ca06d7553be4fce53948ed9b1`)
supersedes historical statements below that make original LBE or Brew a
BirdEye runtime authority/dependency, require LBE preflight before each
mutation, or make ledger records universal execution prerequisites. BirdEye,
LBE, and Brew are independent products. BirdEye owns its reused LBE-derived
capabilities; agents choose when to invoke the optional inspection tool.
BirdEye's active workspace policy and real authorization boundaries govern
BirdEye execution. Ledgers and receipts support accountability and task-specific
acceptance, not universal action gating. Older sections remain historical
evidence and must not be read as the current architecture.

Current deployment evidence: [Current status](CURRENT_STATUS.md). Oracle is the canonical provider; MAIN and MINI are separate execution endpoints.

## Historical local-stabilization records (superseded where conflicting)

BirdEye was being consolidated as a standalone local application. Oracle,
LetterBlack LBE, and Brew are not runtime authorities or required dependencies.
Optional integrations must remain explicitly configured and must not populate
source roots automatically.

## Configuration contract

- The canonical source registry starts with `roots: []` and no SSH targets.
- Memory and Skills roots are optional and remain `null` until added by the
  user through Control Center > Configuration.
- Registered paths are local references only; indexing does not modify source
  files.
- Workspace execution is limited to explicitly registered roots.
- Derived indexes may be reconciled or cleared without deleting source data.

## Acceptance evidence

End-to-end UI acceptance, restart persistence, local index reconciliation, and
Project Memory publication must be recorded here only after each is observed.
Automated tests or a healthy listener alone do not establish acceptance.

## Verified 2026-12-13 evidence

- The canonical HTTP service was restarted as `python -m http_mcp_server` and
  remained loopback-only on `127.0.0.1:8766`.
- The live MCP registry contains 42 tools and `/health` reports the canonical
  BirdEye server.
- The UI removed the temporary `ui-acceptance` root. After restart,
  `/control/api/registry` reported `roots: []` and `ssh_targets: []`.
- The source file used for UI acceptance retained SHA-256
  `5E0F8D20C84191B3234A8AE7FB5975A0971C47C664B04EED3AF64F580EED5169`.
- Startup reconciliation reported zero stale EYES removals with an empty
  registry and did not modify source data.
- Project Memory save/recall could not be verified because MCP initialization
  failed against `agent.letterblack.net/mcp`; this remains a blocker for
  Project Memory publication, not a runtime claim.
- On 2026-12-14, HTTPS and DNS were live at `84.12.191.195`, but the MCP probe
  returned `503 {"error":"MCP backend is offline"}` and `/health` reported
  `"backend_connected":false`. Project Memory publication remains blocked
  until the backend is connected.

- 2026-12-14 local task-ledger implementation: the repository now has a native
  `state/project_ledger.sqlite3` task contract/owed-item ledger and append-only
  `state/project_ledger.jsonl` event record. The live MCP registry exposes
  `ledger_status`, `ledger_record`, `ledger_owed`, and `publication_gate`.
- The Task Planning UI now records task contracts through the local ledger API
  instead of browser localStorage only.
- A live ledger acceptance task and Project Memory owed item were recorded.
  MCP `ledger_status` readback returned one in-progress task, one open owed item,
  and a blocked Project Memory publication gate.
- This ledger is separate from Memory storage; it does not create a competing
  Memory repository or overwrite the existing Project Memory ownership model.

## Oracle recovery 2026-12-14

- Oracle SSH, DNS, TLS, Caddy and VPN reachability were verified.
- `/srv/Birdeye_MCP` was empty; canonical BirdEye source was staged without
  `.git`, `.venv`, `Test`, state, indexes or secrets.
- A loopback `birdeye-mcp.service` was created and restored to active state.
  Caddy now proxies `/health` and `/mcp` to `127.0.0.1:8766`.
- Public MCP initialize succeeded, `/health` reports `tool_count: 46`, and
  `birdeye_status` reports `status: WORKING`.
- Public MCP `ledger_record` and `ledger_status` readback succeeded.
- The local Project Memory owed item was resolved after public readback.
  The local publication gate is ready with `open_owed_count: 0`.
- Memory remains unconfigured on an empty root registry; no duplicate Memory
  database or competing implementation was created.

## Local-only direction and LBE integration reconciliation 2026-12-14

- The user's current direction is to keep BirdEye local until stability is
  proven. The Oracle recovery notes above are preserved as historical evidence,
  not an active deployment plan or authorization.
- The repository root is the main local BirdEye implementation. `Test/` is
  recovery/verification material and is not a separate runtime.
- The existing LBE integration is included in BirdEye under `lbe_system/`.
  Its MCP adapter reuses BirdEye's root, governance, and indexed-search
  authority; Control Center Diagnostics surfaces LBE status through the
  existing modular API.
- The focused integration suite passed on the Main PC at
  `2026-12-14T17:31:45.713+04:00`:
  `python -m pytest -q tests/test_lbe_integration.py` — **5 passed in 0.69s**.
  No application runtime was started; live-service behavior remains unverified.

## MAIN local validation 2026-12-14

At 20:39:51+04:00 on LETTERBLACK, local validation was in progress for
workspace execution, request replay and receipt integrity. Preserve the empty
live registry and use a temporary registered directory for command tests.

### Handoff at 2026-12-14T20:41:55.3416189+04:00 on LETTERBLACK

- Objective was local MCP command and receipt validation. The Dev reference
  was not resolved. The active checkout was already modified at 47a9c7f.
- Before repair the command parser returned "Unsupported request fields: idempotency_key".
  The event file digest differed from the reported hash on Windows. A corrupt
  replay cache allowed dispatch and returned WORKING.
- [MCP dispatch](../mcp_server.py) now checks replay before execution, reserves
  keys, and blocks unreadable or unfinished records. Concurrent requests are
  serialized within one process. Separate server processes and eviction of
  old results remain outside that guarantee.
- [Execution evidence](../execution_evidence.py) writes the exact hashed bytes
  and reports the persisted event count.
- Local evidence from `python -B -m pytest tests -q -p no:cacheprovider --tb=short` was
  11 passed in 1.72s. [HTTP retries](../tests/test_workspace_run.py) used a
  temporary loopback server, one registered test directory and one marker
  write. [Workspace checks](../tests/test_workspace_identity.py) rejected
  unregistered execution. [Receipt checks](../tests/test_requirement_receipt_binding.py)
  verified task binding, file digest and event count.
- `python -B tools/smoke_birdeye_http.py` returned BIRDEYE_HTTP_SMOKE=PASS
  on 127.0.0.1 port 8766. The existing process was not restarted. Registry
  inspection returned no roots. Workspace, Memory and Skills were UNCONFIGURED.
- Pending explicit live restart and root selection, verify the new process
  and requested workspace. No external services or recovery files changed.

### Mixed workspace reconciliation on LETTERBLACK

At 2026-12-14T20:45:25.8850042+04:00, the tracked pytest.ini was missing
from the working tree. Restore its indexed testpaths setting and verify
default discovery separately from the embedded LBE and Test recovery trees.

At 2026-12-14T20:45:46.2098345+04:00, git diff --exit-code for
[pytest.ini](../pytest.ini) was clean. Default pytest collection selected
11 tests under tests/ only. python -B -m pytest -p no:cacheprovider -q
reported 11 passed in 1.65s. This excludes 120 test files in Test/source
and the separate embedded LBE suite. The 26 staged test deletions remain
unchanged. No full regression or deployment claim is made.

The December 7 Project Memory owner clarification for LET-129 requires
registered workspace policy enforcement. The current command bridge
_authority_gate returns ALLOW without consulting integrated LBE. This
remains unresolved. The December 14 setup record separates Z: and O:.
Get-SmbMapping showed both mappings OK, which proves no application effect.

## MAIN workspace stabilization 2026-12-15

At 11:54:31+04:00 on LETTERBLACK, consolidate the working root, preserve
recovery evidence outside discovery and validate local behavior before a release.
Local master and both tracking refs were 47a9c7f. No stash or second worktree.

### Handoff 2026-12-15T12:11:01+04:00 on LETTERBLACK

- Historical 2026-12-15 checkout on MAIN (since retired; BirdEye moved completely to Oracle `/srv/Birdeye_MCP/current`). HEAD
  47a9c7f has staged, unstaged and untracked work. One worktree, one local
  branch, no stash. Remote services were not contacted. No merge or retirement
  was necessary. The pre-existing Git index was preserved. Review the staged
  deletions alongside restored working files before committing anything.
- The former Test directory, 426 verified duplicate LBE build files and
  historical instructions moved to G:/BirdEye-Recovery/MAIN-20261215 outside
  the checkout. All 630 Test manifest entries matched after relocation.
  The separate adaptive skills ZIP was left unopened for installation and
  unchanged. No cloud or MINI work is part of this acceptance.
- See [architecture](ARCHITECTURE_CONTRACT.md) and [startup](../README.md#start-here).
  The prior environment loaded a different installed LBE. The integration now
  verifies embedded package ownership. VS Code launch JSON and interpreter
  were checked, but an interactive VS Code launch was not observed.
- Local HTTP reloads replaced PID 32816 with 11328, 39656, 37032, 25400
  and finally 30116. At 12:10:40+04:00, one listener on 127.0.0.1 port 8766,
  51 tools and BIRDEYE_HTTP_SMOKE=PASS. The controlled reload reused system
  Python 3.13 at Z. VS Code targets the repo virtual environment and same
  http_mcp_server module. Both local interpreters exercised the HTTP service.
- Browser registration succeeded with HTTP 200. Fresh MCP search initially
  returned scope_empty because the active compatibility database had no
  initial scan. After repairing startup reconciliation, first search returned
  one existing file following restart. Create, change and delete were verified
  separately. Control Center storage, snapshot, diagnostics and health each
  returned 200 with ok true. Storage handles absent Memory configuration.
- An initial guard invocation returned "guard mode requires a deterministic query".
  The adapter now passes the problem and registered context. Live
  cep.manifest_exists returned PASS on exact CSXS/manifest.xml evidence.
  generic.index_present correctly returned INSUFFICIENT_EVIDENCE on index
  evidence alone. Embedded LBE allowed a version probe, escalated an attempted
  write and denied a shell request with no marker created. A write-enabled
  disposable HTTP test produced one marker across concurrent retries.
  These decisions do not prove process isolation or cover all other tools.
- Temporary local Memory adapter and synthetic database returned one matching
  record. The Skills smoke verified discovery, locking, resource and completion.
  The Memory projection reported UNCONFIGURED. No full conversation export or
  permanent source was selected. FreeLLMAPI reported an incomplete local runtime.
  All five temporary registrations were removed. Final registry and corresponding
  workspace and skills index rows were empty. Automatic review blocked cleanup
  of the unregistered BirdEye-MAIN-acceptance-20261215 folder in Windows Temp.
- At 12:10:27+04:00 the MAIN venv pytest run returned 167 passed in 13.32s.
  The embedded authorization, mode, guard runner and tool orchestration suites
  returned 87 passed in 0.51s. These are focused results. The entire historical
  suite and every exposed tool have not been accepted.
- Release remains open. Verify owner-selected persistent sources, Memory
  projection and conversation support, application scope and process isolation,
  remaining integrations and editor launch before freezing a baseline.

### Empty registry acceptance on MAIN, 2026-12-15T12:15:14+04:00

Owner selected an empty persistent registry. Permanent roots are not an acceptance
condition. Verify local discovery, registration lifecycle, process isolation,
Memory and Skills with disposable sources before considering a release.

### Test-index reconciliation and UNC memory archive repair, 2026-12-15T12:38:36+04:00

On LETTERBLACK, revision 47a9c7f, the former MAIN checkout (since retired after moving completely to Oracle `/srv/Birdeye_MCP/current`)
was reviewed before any commit. The 26 pre-existing staged
test deletions were reviewed against the working tree before any commit.

- 21 of the 26 deletions had restored working copies and were unstaged, so the
  index now matches `HEAD` for them.
- Five files were absent from disk. `git checkout HEAD -- <path>` restored them
  from 47a9c7f to obtain direct evidence: `tests/test_linear_gateway.py` and
  `tests/test_local_mini_package.py` pass and are retained.
  `tests/test_app_gateway.py`, `tests/test_control_center.py` and
  `tests/test_control_center_floating_git.py` failed from both `Z:` and `G:`
  because they assert behavior that no longer exists: the string
  `LB Effects Editor` is absent from all current source and `app_gateway.py`
  exposes no effects route, and no control-center module defines a
  `restore_original_letterblack_launcher` route. These three retired files are
  staged as deletions and remain recoverable from 47a9c7f. Restoring them
  reintroduced four failures, so their removal is the correct outcome, not a
  coverage loss.
- [LBE integration](../lbe_system/integration.py) built its read-only archive
  URI with `Path.as_posix()`, which turned a UNC root into
  `file://LETTERBLACK/Main_PC_Share/...`. SQLite rejects that with
  `invalid uri authority: LETTERBLACK`, so memory search failed whenever the
  checkout was reached through `Z:`. `_memory_archive_uri` now emits
  `file:////LETTERBLACK/Main_PC_Share/...`, keeping the host in the path.
- Evidence: `python -B -m pytest -p no:cacheprovider -q` reported 182 passed in
  61.08s from `Z:` and 182 passed in 44.73s from `G:`. Both runs include
  `tests/test_lbe_integration.py` at 6 passed, which failed 2 of 6 from `Z:`
  before the repair. Before the reconciliation the same command from `Z:`
  reported 6 failed, 196 passed.
- No listener, registry, Memory or Skills configuration was changed by this
  work. Live runtime acceptance and process isolation remain open, and no
  commit, tag or push was made.

### Retirement correction and live acceptance on MAIN, 2026-12-15T12:55:31+04:00

The 12:38 entry overstated the retirement. The three staged deletions carried 20
tests, not 20 obsolete tests. Re-running the restored files from `47a9c7f` showed
**4 failed, 16 passed**: the obsolete behavior was 3 tests asserting Book a
removed `LB Effects Editor` dashboard and a removed `restore_original_letterblack_launcher`
route, plus 2 assertions inside otherwise valid route tests. Retiring all 20
tests would have dropped live coverage of Git history, Git commit detail,
GitHub repository validation and GitHub work listing.

Corrective action: 18 of 20 tests are retained. `tests/test_app_gateway.py` keeps
`test_internal_ports_are_dynamic` and drops the two Effects tests.
`tests/test_control_center.py` keeps seven tests and drops the launcher-ordering
assertions in the routes test. `tests/test_control_center_floating_git.py` keeps
all nine and drops only the `LB Effects Editor` assertion. Evidence: the three
files report 18 passed, and the full suite reports **200 passed**, in 72.91s from
`Z:`. Two tests remain retired, both asserting the removed Effects application.

Existing deletions classified by dependency and consumer analysis rather than
filename:

- `eye_inventory.py` hardcoded `ROOT = C:\MCP Local` and wrote the legacy
  `eye_mcp_local_inventory_01.db`. Its `sha256`/`features`/`build` responsibilities
  now live in `eye_database.py` (`_hash_file`, `_file_features`, `sync_all`), and
  no current module imports it. Superseded, not lost. `docs/REPOSITORY_GUIDE.md`
  listed it as an index owner and has been corrected.
- `oracle_index_sync.py` pinned `SHARED = /home/ubuntu/birdeye-control/indexing`
  and exposed Oracle-side hooks (`invoke`, `consume_pending`, `on_mcp_connected`)
  that no current module calls. Oracle-only integration, outside local scope.

Live runtime acceptance on the restarted canonical service (PID 41940, replacing
30116, one listener on `127.0.0.1:8766`, `/health` tool_count 51):

- A06 initialize and tools/list over real Streamable HTTP: 51 tools.
- A07 register, inspect and remove a disposable root through
  `/control/api/registry`: 200, 200, 200; registry `roots: []` before and after.
- A08 allowed execution in the disposable write-allowed root: `python --version`
  and `git status --short` both WORKING with exit 0.
- A13 `lbe_status` WORKING, memory archive read-only with 16 memory records and
  83,670 indexed file records opened through the UNC path, which the 12:38 URI
  repair made possible in the live process.
- A14 blocked shell request denied with `LBE DENY` and no navigation around it.
- A22 empty registry, Memory and Skills reported honest empty states
  (`Memory is not configured`, skills catalog total 0).
- A12 all Control Center and diagnostic routes returned 200; `git?root=bad-root`
  returned 404, which is the correct rejection.
- **A09 does not pass.** A newly registered root reports `indexed_files: 0` with
  root status PARTIAL, `eyes_rebuild` returns WORKING, and search still reports
  no match. Registration alone does not populate the index, so indexing
  convergence requires a restart-time scan. This is an operational defect and
  remains open.
- A01, A03, A04, A11 as a loaded skill, A15, A16, A17 and interactive browser
  interaction were not exercised in this session and are not claimed.

No tag was created, because A09 is a demonstrated failure and the baseline is not
accepted yet.

### A09 correction: sequence error, not an indexing defect, 2026-12-15T13:14:38+04:00

The 12:55 entry recorded A09 as an open defect. That conclusion was wrong and is
superseded here. The root cause was the test sequence, and the live API had
already stated the requirement in the same response the test read.

- `control_center_api.update_registry` returns `restart_required: true` on a
  successful `add_root` or `remove_root`. The acceptance probe read only `ok` and
  `error`, so it discarded the field that answered the question.
- `http_mcp_server.lifespan` calls `bird.reconcile_registered_indexes()` and
  `bird.start_watcher(ctx)` at startup, and starts the watcher only when an
  enabled, index-enabled root exists. With an empty registry the watcher stays
  idle, and `eyes_rebuild` rebuilds the existing projection rather than
  discovering new files.

Corrected live evidence, same disposable fixture, `LETTERBLACK`:

- Register `a09-fixture` at `C:/Users/.../birdeye-a09-xq7uu5p7` with class
  workspace and write_allowed: `ok: true`, `changed: true`,
  `restart_required: true`, which the API reports before any restart.
- Before restart: `indexed_files: 0`, root status `PARTIAL`, search returned no
  results. This is the documented behavior, not a fault.
- Controlled reload `41940 -> 40876` through `tools/reload_birdeye_http.py`.
- After restart: `indexed_files: 1`, `hashed_files: 1`, `unresolved_files: 0`,
  status `CURRENT`, `last_run_status: completed`, and search returned
  `a09-fixture/a09_marker.txt` both normally and with `verify_freshness: true`.
- Removal returned `restart_required: true` again; the fixture directory was
  deleted. A final reload `40876 -> 39456` leaves the service on the owner-chosen
  empty registry with one loopback listener, 51 tools and `/health` ok.

A09 passes when run as registration, restart, indexing, retrieval. No indexing
code change is justified by the earlier result.

Open contract question, recorded but not acted on: a root record is
`{id, path, class, enabled, index, hash, git, permission}` and carries no machine
or system owner, so a path is bound to whichever service owns the registry rather
than to an explicit system identity. The owner's model is system first, then
path: the system owns its paths, so adding a path inside an active system should
update that system's index through the existing runtime instead of requiring a
process restart. Under that model the `restart_required: true` on `add_root` is a
design mismatch, and the scoped repair is to reconcile the changed root and start
the watcher in-process after a successful registry mutation, reserving
`restart_required` for changes that genuinely need a new process. That repair is
not implemented.

### Original architecture sequence reconciliation — MAIN, 2026-12-15T13:39:45+04:00

On LETTERBLACK, current checkout HEAD was `b8c4a008eedaa55ad288bde285cc3d552412d3b9`.
Objective: record the supplied original architecture and required execution
gates before implementing further capabilities. Sources are the user's supplied
Implementation Assessment excerpts (records 42, 164 and 167) and the recovered
untracked planning files [01 — LBE governance](../Plan/01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md),
[02 — tool architecture](../Plan/02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md)
and [BirdEye implementation plan](../Plan/BIRDEYE_IMPLEMENTATION.md). The full
historical Implementation Assessment Markdown was not available. The current
service and external systems were not contacted or changed.

- The required order is Stage 0A architecture/governance, Stage 0B tool
  ownership/dependency mapping, Stage 0C LBE/A1 enforcement and isolation,
  local implementation, automated full-contract acceptance, then Oracle
  readiness. Local is the controlled completion environment, not a reduced
  standalone target. Oracle deployment remains gated.
- Target ownership and the separation of system registration, project
  registration, capability registration, MCP authentication and task
  authorization are recorded in [the architecture contract](ARCHITECTURE_CONTRACT.md).
  Oracle's canonical cross-machine EYES projection is now recorded separately
  from the local observation ledger and query replay contract. The deployed
  Oracle receiver, acknowledgement and fold remain unreconciled.
- Static routing inspection found `workspace_run` and
  `workspace_run_sequence` call the workspace bridge and its embedded LBE gate.
  `desktop_action` and `browser_action` also call through `run_command`, but the
  inspected gate derives a coarse workspace `inspect`/`modify` capability; this
  does not prove action-, target- or network-specific authorization.
- `mcp_server.py` dispatches EYES rebuild/retirement, ledger writes, Skills,
  image generation/delivery and shared-content extraction through separate
  code paths. The loop server directly writes its dedicated loop registry.
  A common LBE/A1 task-authorization decision is not evident at those dispatch
  points. Stage 0B must inspect their callees and map read/write effects,
  ownership, dependencies, permissions and failure behavior before proposing
  any shared enforcement change.
- Existing tests exercise command-surface denial and no-effect behavior,
  timeout child cleanup, environment filtering, and rejection of an external
  command path. These are bounded workspace-command checks, not proof of
  filesystem, network or credential isolation across every tool. No new test
  was run for this documentation and static-inspection update.
- The recovered `oracle_index_sync.py` remains untracked, dormant and untested.
  It reads a separate `sources.json` registry and writes EYES ledger entries
  directly; do not activate or integrate it as-is. At
  2026-12-15T13:42:30+04:00, the local `config.json` and `eye_workspace.json`
  files had empty root lists, and the optional EYES Memory and Skills roots
  were null. The live service was not checked.
- The recovered planning documents explicitly mark Stage 0A/0B PARTIAL and
  Stage 0C BLOCKED for source execution/application testing. They require the
  complete LBE clone dispatch and the authorized isolation boundary before
  implementation. Although the plans contain an older Test-only edit boundary,
  this active task's MAIN-checkout instruction designates the repository root;
  do not use historical Test copies. Source implementation remains gated on
  Stage 0C.

Current gates: Stage 0A is documented from available excerpts and recovered
plans; Oracle's canonical cross-machine EYES projection is now distinguished from
the local ledger and replay contract. Stage 0A remains partial pending LBE clone
parity, dispatch ownership and source/runtime reconciliation.
Stage 0B has only an initial static routing map. Stage 0C, local implementation,
full acceptance and Oracle readiness remain open. No release or overall
completion claim is made.

### Preliminary source-routing evidence — MAIN, 2026-12-15T13:40:34+04:00

Read-only inspection of current source found that `machine_ssh_target.py`, not
`remote_transport.py`, routes selected workspace calls over verified SSH.
`remote_transport.py` is a separate lease-and-token TCP bridge to BirdEye stdio.
The source also shows browser and desktop operations entering the workspace
bridge, while EYES maintenance, Skills mutations, ledger writes, image
generation/delivery, shared-chat saving, Linear writes and loop-state changes
have separate dispatch paths and additional local/provider checks. The
route-by-route findings and unresolved evidence are recorded in
[the reconciliation addendum](./ORIGINAL_PLAN_RECONCILIATION.md).

This is preparatory evidence only: Stage 0A is still partial, so Stage 0B has
not been closed or advanced. No live tool listing, MCP call, provider request,
browser/desktop action or isolation probe was performed. The corrected source
mapping does not change the empty local configuration or authorize implementation.

### EYES ownership clarification — MAIN, 2026-12-15T13:41:13+04:00

The original target's Oracle-owned canonical cross-machine projection is
recorded in [the EYES replay contract](./EYES_REPLAY_PROJECTION_CONTRACT.md)
without replacing the local replay mechanics. Local source files remain
authoritative for their content; the local durable EYES database records
observations and its query database is a rebuildable projection. Oracle remains
the target owner of the cross-machine canonical projection after local
acceptance and authorized integration. Receiver, acknowledgment, deduplication
and fold behavior remain unverified; no ingestion or remote service was
activated.

### Registration source reconciliation — MAIN, 2026-12-15T13:42:30+04:00

Static inspection found that Control Center writes `config.json` and mirrors
its roots into `eye_workspace.json` and optional Memory/Skills EYES files via
the existing atomic persistence helper. `workspace_bridge` reads
`config.json`; the normal `agent.Context` path prefers `eye.py`'s EYES domain
files. This is one Control Center registration flow with synchronized
representations, not evidence for a new registry. The current local
`config.json` and `eye_workspace.json` have empty root lists; Memory and Skills
roots are `null`. The service was not contacted.

`add_connection` stores an SSH target and an absolute default workspace path,
but does not attach a registered project root to a machine. Static inspection
also found a possible mismatch: the SSH adapter forwards that path as the
remote `workspace` value, while `workspace_bridge.resolve_workspace` accepts a
registered ID. `workspace_identity` separately accepts an existing absolute
directory. No targeted `machine_ssh_target` test was found in `tests/`; remote
`workspace_run` behavior remains unverified and is not being probed before
Stage 0C.

### Operational-record path check — MAIN, 2026-12-15T13:42:49+04:00

The expected operational-record path `C:\Birdeye_MCP` and its README,
manifest, workspace state, acceptance record and handoff template were absent.
The active checkout also has no root `MANIFEST.md` or `WORKSPACE_STATE.json`.
No historical recovery copy was imported and no substitute manifest, state or
template was created. This status file records the current MAIN findings.

### Embedded LBE clone source reconciliation — MAIN, 2026-12-15T13:44:22+04:00

Static inspection found that `lbe_system/source/pyproject.toml` exposes an
`lbe` product entry point and the embedded package contains
`GovernedToolOrchestrator`. BirdEye's `lbe_system/integration.py` exports five
read-only LBE tools, while `workspace_bridge` calls the mode/authorization
resolver directly. Full CLI feature parity and routing every BirdEye
execution through the clone remain unproven; a resolver call is not proof of
the complete clone lifecycle.

No LBE product command, source test, or runtime path was executed. Reconcile
clone parity and dispatch statically, then remain gated on the authorized
Stage 0C route before application tests or execution.

### Workspace execution now dispatched by the LBE clone, 2026-12-15T14:01:55+04:00

The gap recorded above is closed for the workspace execution surface, and the
remaining gap is narrowed to named routes. Implementation, not documentation, is
the substance of this entry.

Change in `workspace_bridge.py`:

- `_authority_gate` is deleted. It imported `mode_controller` and
  `authorization_resolver` and called `resolve_authorization` itself, so the clone
  never saw a tool registration, an argument check, or a receipt.
- `_authority_inputs` now only derives facts from the registered root
  (`mode`, required capability, `explicitly_forbidden`, `intent_scope_conflict`,
  `destructive`) and holds no verdict.
- `_governed_execute` registers `workspace.inspect` or `workspace.modify` in the
  clone `ToolRegistry`, builds a `ToolExecutionContext`, calls
  `GovernedToolOrchestrator.invoke`, and maps the resulting `ToolReceipt` into the
  `authority` block (`dispatch`, `tool_id`, `receipt_id`, `status`, `error_code`).
  The subprocess runner is the tool handler, so an unauthorized request never
  reaches a process.
- `run_command`, `run_sequence` (per step) and the diagnostic `execute` route all
  enter `_governed_execute`. `_append_journal` now records `receipt_id`.

Live evidence on `LETTERBLACK`, service reloaded `29708 -> 32952`:

- Allowed `git status --short` in a disposable write-allowed root:
  `decision: ALLOW`, `dispatch: governed-tool-orchestrator`,
  `tool_id: workspace.modify`, `receipt_id: receipt-5006cb7c...`, `status: EXECUTED`,
  exit 0.
- Blocked `powershell -Command New-Item ...`:
  `LBE DENY: Operation is explicitly forbidden by active policy. (receipt ...)`
  and the target file was **not** created, proving the handler never ran.
- Intent/scope conflict (`capability: inspect` on a mutating command):
  `LBE ESCALATE: ... (receipt ...)`, no execution.
- Two-step sequence: both steps dispatched with distinct receipts
  (`receipt-7d074ead...`, `receipt-d7ff46ba...`).
- `state/workspace_journal.jsonl` now carries `receipt_id` on `LBE_DENY`,
  `LBE_ESCALATE` and `LBE_ALLOW` records.
- Disposable root removed; registry returned to `roots: []`.

Regression evidence: full suite **200 passed** in 72.65s after the change.

Remaining gaps are enumerated with exact prerequisites in
`docs/EXECUTION_ROUTE_MAP.md`: B1 no process-lifetime orchestrator, so escalation
cannot be approved across calls; B2 `desktop_action`, `image_generate`,
`image_deliver`, Browser Relay and remote/SSH execution have no registered
`ToolSpec`; B3 the owner's arbitrary-argv policy and the clone's intentional
registered-catalog model now meet in one place and need owner ratification; B4 no
root carries a machine owner, so machine-aware routing is still absent.

"Sole authorization authority" is therefore proven for `workspace_run`,
`workspace_run_sequence` and the diagnostic route, and **not** proven for the four
surfaces in B2.

## 2026-12-15T15:30:00+04:00 V1.2 stabilization, B1-B4 unification, UI shell wiring, and live watcher reconciliation on MAIN

Independent inspection across the V1.2 runtime, governance, UI modules, Linear gateway, and remote access lease identified and resolved the following concrete deficiencies on MAIN (`LETTERBLACK`):

- **Linear issue search (`linear_gateway.py`)**: Replaced deprecated GraphQL `issueSearch(query:$term, first:$limit)` with `searchIssues(term: $term, first: $limit)` including `state { name }` and `project { name }`. Live `linear_search_issues` and `/control/api/integrations` `linear_search` now succeed against the Linear API.
- **Control Center lease parity & remote stdio (`remote_transport.py`, `control_center_modules.py`)**: Updated `_load_lease` / `lease_is_open` to accept ISO-8601 `expires_at` and `idle_minutes` written by Control Center alongside legacy `last_activity`, synchronized `last_activity` on `open_access`, and updated `_spawn_mcp` from `loop_mcp_server.py` to canonical `mcp_server.py --stdio`.
- **B1–B3 unified governance (`workspace_bridge.py`, `mcp_server.py`, `browser_mcp.py`, `image_delivery.py`)**:
  - Replaced per-call `GovernedToolOrchestrator` instances with a lock-guarded process-lifetime orchestrator and shared `ToolRegistry` supporting `approval_granted=True` continuation across calls for matching `operation_id`/`request_id`, plus collision-free per-call sequence `operation_id`s in `run_sequence`.
  - Enforced `governance.json` `blocked_commands` rules inside `_authority_inputs` and surfaced structured `LET-129` diagnostics (`decision`, `failure_kind`, `rule`, `expected`, `found`, `receipt_id`, `operation_id`).
  - Routed `desktop_action`, `browser_action`, `image_generate` (adding Gemini image models to `_IMAGE_GENERATE_SCHEMA`), and `image_deliver` (confined to `state/images` and enabled `write_allowed` roots before API/disk writes) through `governed_tool_invoke` without requiring `BIRDEYE_DIR` in `config.json`.
- **B4 machine-aware root ownership (`machine_ssh_target.py`, `workspace_bridge.py`, `control_center_api.py`)**: Added optional `machine` ownership on roots (`add_root`/`update_root`) and decoupled optional `birdeye_root` / `default_workspace_id` from `default_workspace` in `add_connection`; updated `machine_ssh_target.py` and `resolve_workspace` to route remote-owned roots via matching `ssh_targets` or fail closed (`SSH_TARGET_UNAVAILABLE` / `REMOTE_ROOT_LOCAL_EXECUTION_FORBIDDEN`) without local fallback.
- **Dynamic roots, live watcher stability & backup restore (`mcp_server.py`, `http_mcp_server.py`, `control_center_api.py`, `control_center_modules.py`, `birdeye_watcher.py`)**: Replaced static `MEMORY_ROOT`/`SKILLS_ROOT` reads with `_active_memory_root()`/`_active_skills_root()` (preserving test monkeypatches), preferred non-`skills` `knowledge` roots in `_knowledge_root`, implemented `_sync_eyes_from_config` + `refresh_live_runtime()` + watcher restart hooks (`restart_required: false` on live refresh), and excluded transient `.skills/` metadata churn from `birdeye_watcher.py` with exception-safe handler guards so rapid skill lock updates cannot stall live workspace indexing.
- **Control Center modular UI shell (`control_center.js`, `control_center.css`)**: Added `window.BirdEyeShell` (`ui`, `api`, `state`, `registerModule`), dynamic `/control/api/modules` + `/control/modules/*.js` loading (`tunnels`, `integrations`, `runtime`, `governance`, `diagnostics`), dynamic capability-network sizing, and `installAppControls()` boot initialization (`Ctrl+K` jump & `#hash` navigation).

Verified evidence after edits:

- Live `http://127.0.0.1:8766` end-to-end verification (`tools/smoke_birdeye_http.py` = `PASS`; live `/control/api/*` + `/control/modules/*.js` HTTP 200; live `linear_search_issues`; no-restart registration of disposable workspace/memory/skills roots with immediate `birdeye_search`, `memory_recall`, full `skills` `catalog -> resolve -> fetch_locked -> resource -> complete_task`, and `lbe_workspace_profile`; live watcher indexing of newly created workspace files; `workspace_run` `ALLOW`, `DENY`, `ESCALATE -> approval_granted=True`, `desktop_action`, `image_deliver` allow+deny, and `SSH_TARGET_UNAVAILABLE` fail-closed remote-owner routing; restored clean empty `config.json` `roots: []`, `ssh_targets: []`).
- `tests/test_v12_completion_regressions.py`: 8 passed. Full pytest suite: 208 passed (`task-378`) prior to the final `birdeye_watcher.py` / `control_center_api.py` fixes; 207 passed, 1 failed (`task-558`: `tests/test_skills_tool.py::test_memory_mcp_has_no_skill_tools` failed because external `C:\MCP Local\Memory` was absent on `C:\`).

## 2026-12-15T16:05:00+04:00 Reconciliation addendum: external test removal, governance autonomy, consolidation, and remote GPT boundary

- **External dependency removed (`tests/test_skills_tool.py`)**: Replaced the hardcoded external `C:\MCP Local\Memory` import in `test_memory_mcp_has_no_skill_tools` with a self-contained BirdEye test validating `memory_*` / `skills` tool and parameter isolation directly against `_TOOL_DEFINITIONS` and `http_mcp_server._tool_names()`.
- **Governance reconciliation (`governance.json`, `workspace_bridge.py`, `mcp_server.py`, `browser_mcp.py`, `control_center_modules.py`)**: Removed blanket `"powershell"` / `"pwsh"` bans from `governance.json` and honored owner-authorized `permission: "write_allowed"` workspaces (and open `state/access_tunnel.json` leases) for non-obfuscated PowerShell commands while keeping `-EncodedCommand` / `-enc` / `Set-ExecutionPolicy`, destructive commands, and `read_only` shell wrappers denied. Removed caller-supplied `approval_granted` from MCP tool schemas so MCP agents cannot self-approve `ESCALATE` decisions; escalated operations now continue only after explicit owner approval recorded in `state/lbe_approvals.json` via Control Center `POST /control/api/governance` (`action="approve_operation"`).
- **Consolidation inventory**: Verified BirdEye databases (`state/workspace.db`, `state/project_ledger.sqlite3`, `state/lbe/source-workspace.db`, `eye_Databa/eye_*_{data,query}_01.db`), logs/journals (`state/*.log`, `state/*.jsonl`), receipts/backups/images (`state/executions/`, `state/config_backups/`, `state/images/`), and configs (`config.json`, `governance.json`, `eye_*.json`) reside inside `Z:\`. Explicit external references are limited to per-user DPAPI secrets (`%LOCALAPPDATA%\BirdEye\connections\linear.dpapi`), local Gemini MCP client config (`~/.gemini/config/mcp_config.json`), optional sibling `../freellmapi-sharekit/runtime`, and preserved Oracle/MINI transport scripts (`tools/oracle-gateway/maintain-reverse-tunnel.ps1`, `machine_ssh_target.py`).
- **Scope & live boundaries**: Local loopback HTTP MCP (`127.0.0.1:8766`) and live E2E checks (`task-676`, `tools/smoke_birdeye_http.py` = `PASS`) are **WORKING**. Remote GPT -> MAIN invocation via Oracle is **BLOCKED / NOT PROVEN** in this MAIN-first checkout (`WireGuardTunnel$birdeye-oracle-mini` absent, `~/.ssh/id_ed25519` absent, reverse tunnel `18766->8766` inactive, and `127.0.0.1:8766` bound loopback-only without bearer/HTTPS ingress). `config.json` remains intentionally clean (`roots: []`, `ssh_targets: []`, `UNCONFIGURED` EYES domains) per `LET-121` until production host paths are registered.
- **Post-edit test verification (`task-680`)**: Full pytest suite **208 passed** in 90.13s (0 failed, 0 skipped).

## Deviation-removal fix — Oracle canonical EYES authority (2026-12-15)

Committed-history deviations from the four commits `e0dd97f`..`9139fd1` are removed
as roles/transports only; no complete source files are deleted and the preserved
uncommitted V1.2 work (B1–B4 unification, governed bridge dispatch, machine-owned
fail-closed routing) is retained as-is.

- `eye_query.py` (`birdeye_status`): EYES authority is now declared as
  `authority: oracle` with `canonical_authority: oracle`; the local databases keep
  their existing observation-ledger/replay mechanics (`local_role:
  observation-ledger`, `local_projection_enabled` unchanged). This conforms status
  reporting to `EYES_REPLAY_PROJECTION_CONTRACT.md` §7 instead of representing the
  local projection as canonical.
- `http_mcp_server.py`: startup now calls `oracle_index_sync.on_mcp_connected()`.
  The consumer remains env-gated (`BIRDEYE_RUNTIME_PROFILE=staging`,
  `BIRDEYE_CLOUD_PROFILE=1`, `BIRDEYE_ORACLE_INDEX_ROOT`), so the local MAIN
  runtime is unchanged while an Oracle staging runtime connects the restored
  Oracle EYES sync (inspect/manifest/apply/finalize, ack/checkpoint fold) that
  `9139fd1` left unconnected.
- Workspace Bridge transport: the obsolete direct-resolver path (`_authority_gate`)
  was already deleted by `9139fd1`; the diagnostic bridge route and
  `remote_transport` lease remain governed/tested surfaces and are preserved.
- Redundant local runtime retirement remains conditional on the Oracle runtime
  being operational; it is not retired by this change.

### Recovered December 7 workspace manifest — 2026-12-15T18:28:55+04:00

The complete recovered planned BirdEye workspace manifest has been reconciled
from the supplied December 7 evidence. Its recorded manifest version is
`1.0.0`, its governance policy is `LB-WORKSPACE-GOVERNANCE-V1`, and it contains
167 entries: 86 files and 81 directories.

The manifest is historical planning evidence. It declares implementation as
`not_started`, release as `not_created`, and runtime enforcement as `unverified`.
It is not the manifest of the subsequently completed local implementation and
must not be imported into runtime configuration or mistaken for deployed source.

The earlier manifest had 114 entries; the December 7 manifest supersedes it for
historical structure reconciliation. The supplied evidence names
`Pasted text(20261207-113921).txt` and
`birdeye-coding-master-surroundings-20261205.log`. Those source files were not
found in the MAIN checkout or the configured Downloads locations during this
recording, so their raw JSON and SHA-256 integrity data are not locally
verifiable here. No manifest copy, runtime root, Oracle connection or
historical source snapshot was activated.

The manifest is preserved in
[the recovered-workspace reconciliation](./RECOVERED_WORKSPACE_MANIFEST_20261207.md).
It records the planned adapters, capabilities, source, evidence, skills, Test,
Plan, tools and operational history structure. It does not authorize:

- creating duplicate registries or controllers,
- restoring historical source snapshots as active runtime code,
- activating dormant Oracle index synchronization,
- declaring the implementation complete,
- or replacing owner-selected live configuration.

### Workspace-wide organization correction — MAIN, 2026-12-15T18:34:58+04:00

The objective is to keep the BirdEye workspace coherent as a whole, not merely
to make Git report a clean worktree or reproduce the historical manifest tree.
On LETTERBLACK, the three recovered planning documents were found under
`Test/Plan/`, although they are design references rather than tests or runtime
source. They have been moved to the root `Plan/` area, matching their role and
the recovered workspace's intended organization. The now-empty `Test/Plan/` and
`Test/` directories were removed. Active tests remain in `tests/`; active
runtime modules remain at the repository root as required by the current
architecture and README startup procedure.

References to the moved planning documents were updated. The recovered
167-entry manifest remains historical planning evidence; its planned
`source/`, adapter and capability directories are not added as empty placeholders
and no runtime files, databases, registries, secrets, or owner-selected
configuration were moved. The separate operational-record workspace remains
outside this source checkout; its absent manifest/state/acceptance files were
not recreated here.


## Structured layout - 2026-12-15

The owner's subsequent layout request supersedes the flat layout described
above. Follow [the current workflow](../README.md#workspace-and-installation-workflow)
and the manifest for the selected host. References to flat source paths and
numbered download filenames in earlier entries describe historical revisions.

## MAIN validation on 2026-12-15 at 23:59 GST

The BirdEye suite passed 225 tests. A focused rerun passed all eight tests in
test_main_lifecycle.py and test_lbe_integration.py. The embedded authorization
resolver, guard runner, mode controller and tool orchestration suites passed
87 tests. The HTTP smoke check passed on loopback port 8766.

Chromium exercised Control Center Configuration on a temporary installation
created by tests/test_main_lifecycle.py. Registration of ui-main on port 58127
persisted on restart at 58670 with one workspace file indexed. Removal through
the UI persisted on restart at 49846 with zero indexed files. The original
proof.txt still contained orchid742 after each phase.

MAIN stayed running with zero registered roots and null Memory and Skills
paths. Read-only SQLite checks found zero workspace roots and files and no
EYES file or embedding rows. Historical change records remain. This check
did not restart the persistent listener, publish Project Memory or establish
release acceptance for every tool.

## LET-113 task acceptance on MAIN, 2026-12-16 GST

The existing local workspace command and sequence paths now compare approved
ledger requirements to fresh file changes through the embedded LBE completion
gate. See README.md for the supported contract and policy assumptions. The
persistent MAIN registry remained empty. No approval was added to host policy.

The BirdEye suite passed 238 tests. Nine focused embedded LBE suites passed
121 tests. A separate read-only check of 11 disposable receipts verified event
and receipt digests, task links, approved payload hashes and per-file results
(4 PASS, 2 FAIL, 5 UNVERIFIED). Disposable HTTP execution
bird-20261215-201238-748bc2a8 persisted its satisfaction result. After the file
changed and the server restarted, replay supplied no fresh acceptance and
left the changed bytes intact.

LET-113 stays open. File checks depend on trusted host policy and do not
authenticate the approving principal. Automatic correction/retest, independent
signed closure and the external auditor's runtime bindings remain unverified.
The persistent listener was not restarted. No Project Memory receipt was issued.

## LET-113 acceptance and recovery correction, 2026-12-16 GST

Sources checked on MAIN were Downloads/session01.txt section 8 (text at byte
9566677), both November 17 execution prompts under the shared governance
index (identical SHA-256 7B2FFA1919487D762CE88E5AA8EF70D6201D1CF09EA6B9F327CC5DD0CBA25705),
the six-phase Coding Master contract and LET-113. The account release of
private BirdEye Coding Master is 0.3.37. All 13 overlay files matched readback.
The local cache observed in this session was 0.3.36. Account publication
does not establish activation in existing sessions.

MAIN tests ran with python -B -m pytest tests -q --tb=line -p no:cacheprovider.
The initial focused failures were four command-vs-task status assertions and
an incorrectly escaped test fixture. The corrected focused suite passed 40.
After controller dependency changes the full suite passed 252. Coding Master
passed 40 tests with python -B -m unittest discover -s tests. Its goal repair
test captured the failure, performed an adapter repair and retested the
original command after independent effect reconciliation.

A separate read-only check of 50 disposable task receipts validated their
digests and event linkage, including 44 NOT WORKING and six WORKING outcomes.
Eight untrusted approval cases were rejected. Three replay checks preserved
later file changes. HTTP fixture bird-20261215-203653-3d775277 used a temporary
Ed25519 key substituted only at the staged OS trust lookup. Signature, ledger
payload, command events and artifact evidence were read back independently.
This supersedes the earlier editable digest approval model.

The reload guard rejected the G drive spelling. The Z drive resolved to the
same checkout and matched the listener. Guarded reload changed PID 38820 to
39252. HTTP smoke passed on 127.0.0.1:8766. The live catalog exposed 47 tools
and the dependency schema. Both task execution tools rejected an unregistered
workspace with NOT WORKING. The persistent registry remained empty.

LET-113 remains open. MAIN has no machine-provisioned TaskOwnerEd25519 key.
No private key or production approval was created. The signed positive case
is disposable only. Formal signed closure, activation of host-bound independent
verification, and system-wide automated recovery remain outside this proof.

## LET-113 audit evidence on MAIN, 2026-12-16 GST

The original 12 Linear criteria remain open for independent acceptance.
Requirement receipts preserve audit_finding separately from acceptance_satisfied.
Legacy NOT WORKING on an unsatisfied gate does not establish command failure.
Use failed_command_ids for explicit command failures and inspect the underlying
command observations. An empty list alone cannot establish success.

Four regression cases failed before the repair and passed after it. The full
tests/test_execution_reconciliation.py suite passed 42 tests. Separate readback
verified 46 disposable receipt and event digests and linked evaluations. Both
stale retries retained both expected files without proving a fresh effect.
Fixture keys confer no production authority. No live reload or signed closure.

## LET-113 telemetry and audit continuation on MAIN, 2026-12-16 GST

The turn-three session left the two-client lifecycle coverage in
tests/test_main_lifecycle.py, Control Center receipt/event hash verification
and Linear issue lookup in source/control/control_center_api.py and
ui/control_center.js, receipt isolation in tests/test_v12_completion_regressions.py,
and a guarded reload from PID 39252 to 37072. This continuation preserved those
changes and verified the focused and full suites.

`python -B -m pytest tests -q --tb=short -p no:cacheprovider` completed with
254 passed in 171.95s (0:02:51), EXIT=0, receipts before=264 after=264 at
2026-12-16T02:15:42+04:00. The focused Control Center and V1.2 regression run
passed 17 tests in 9.50s with receipts before=264 after=264. Live readback
mapped 264 receipts: 33 HASH_MATCH and 231 UNVERIFIED, with zero MISMATCH
records; 11 HASH_MATCH receipts carry overall PROVEN and 22 UNVERIFIED.

`/control/api/history?root=__birdeye__` previously returned ok=True scanned=264
records=0. The handler now treats the built-in `__birdeye__` selector like
`__all__`, and tests/test_control_center.py asserts that the returned first
record is HASH_MATCH and that tampering events returns HTTP 409. Guarded reload
at 2026-12-16T02:16:26+04:00 to 02:16:33+04:00 changed PID 37072 to 17780
(state completed, ok=true, 47 tools). HTTP smoke passed on
http://127.0.0.1:8766/mcp; /health reported 47 tools; live history without a
root, with root=__birdeye__, and with root=__all__ each returned 25 records with
integrity HASH_MATCH. The live linear_status call reported status WORKING,
credential_stored=false, credential_usable=false, write_enabled=false, and
linear_get_issue returned LINEAR_NOT_CONNECTED. The live 47-tool catalog
matched Oracle's 47 names and input fields (sorted mapping SHA-256
b8292d5c62e03787425559d81e56256bbab18a5e0d560b455c121e4ff953c10b); Oracle was
read only and runs older Control Center assets.

The LET-123 per-tool family mapping (47 tools across 11 families: Control,
Evidence, Execution, Governance, Integrations, Knowledge, Ledger, Loops, Media,
Memory, Models) is recorded in the Desktop operational workspace handoff
`changes/2026-12-16-let-113-let-123-main-audit-handoff.md`. LET-124 remains
open: the live schema assigns a machine `target` only to publication_gate, not
the Memory tools. The inherited circuit-breaker helpers in
source/workspace/workspace_bridge.py (CIRCUIT_FAILURE_THRESHOLD, _circuit_path,
_intent_for, _failure_class, _load_circuits, _save_circuits,
_record_circuit_result) have no callers; circuit_key is never set and the
RunRequest/RunSequenceRequest intent fields are parsed but unused while the MCP
tool description advertises scoped failure reconciliation and circuit breaking.

Before this entry, python -B verify.py reported Shared source SHA-256
c0a5021193cb161519e5f426c747eee87f724d42718521d4d5b6b741cd9c07a0 and
WORKSPACE_MANIFEST.json OK: 569 files, 48 directories. After appending it,
verify.py --refresh followed by verify.py passed; the final hash is recorded in
the Desktop handoff and final audit report.

LET-113 remains open with all 12 original criteria retained. Independent
production acceptance, owner-pinned approvals/TaskOwnerEd25519 authority,
automatic diagnosis/correction/retest enforcement, proactive repeated-failure
invocation and receipt-backed recovery remain unverified or blocked. No
Linear API credential or Linear MCP is available in this continuation, so
Linear statuses were not updated. No commit, tag, or push was made.

## LET-113 circuit wiring and independent receipt audit on MAIN, 2026-12-16 GST

The existing repeated-failure circuit helpers in
source/workspace/workspace_bridge.py are now wired into the real workspace
execution choke point without adding a circuit manager or control plane.
`_governed_execute` resolves request intent (explicit or argv-derived), assigns
`circuit_key = workspace:intent`, computes the canonical context-evidence hash,
and checks persisted circuit state before LBE dispatch. A tripped circuit blocks
before any process starts, creates no execution receipt or command effect, and
journals `WORKSPACE_CIRCUIT_OPEN` with `decision=CIRCUIT_OPEN` details. A fresh
truthy `context_evidence` with a different hash permits one bounded attempt;
success clears only that circuit key, while repeated failure reopens it after
the inherited threshold of two failures. `_record_circuit_result` runs under
`_ORCHESTRATOR_LOCK`; state is stored in the existing workspace-local
`state/workspace_circuits.json`. `workspace_run`, `workspace_run_sequence`, and
the diagnostic bridge `execute` route now pass intent/context evidence and
record failures through the same helpers. In a task sequence, CIRCUIT_OPEN is
deferred like DENY/ESCALATE, explicit independent steps can continue, and any
deferred operation keeps task status and completion gate at NOT WORKING.

Registered regressions cover failure classification, explicit and derived
intent, threshold activation, persistence, workspace/intent scoping,
pre-dispatch blocking with no effect or receipt, bounded new-evidence recovery,
successful clearing of only the target circuit, sequence continuation, task
reconversion to WORKING after corrected retry, and the diagnostic route. The
focused circuit regressions passed 7 tests in 23.69s. The full suite
`python -B -m pytest tests -q --tb=short -p no:cacheprovider` passed 262 tests
in 222.22s (EXIT=0) at 2026-12-16T03:14:42+04:00 through 03:18:26+04:00 with
receipts unchanged at 264 before/after and 102 dirty Git entries preserved.

An isolated end-to-end acceptance demonstration ran through the existing MCP
invoke/workspace bridge path using a disposable temporary workspace/config and
a disposable Ed25519 key substituted only at the staged OS trust lookup. Base:
`C:\Users\Letterblack\AppData\Local\Temp\opencode\let113-circuit-e2e-zzob9grt`.
Two controlled failures produced exit code 3 and persisted
`project:deliver` with count=2, tripped=true, failure_class=process_failure,
evidence_hash 44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a.
A tripped task attempt returned NOT WORKING with decision CIRCUIT_OPEN, created
no effect files, and kept receipt count at 2 before/after. An independent intent
completed with exit code 0 and file content `ok` while `project:deliver`
remained tripped. A retry with new context_evidence returned WORKING,
satisfied capture and second, wrote both artifacts with SHA-256
2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881, cleared the
circuit, and produced evidence_hash
86f534dcab7f4e1482e2dd1dd5581256cb8e142188b808c1294c84f3c8e4adbb. A forged
approval produced NOT WORKING. Five disposable receipts
(bird-20261215-231834-3f82afc3, bird-20261215-231836-646dd6ff,
bird-20261215-231837-15089888, bird-20261215-231839-16923880,
bird-20261215-231841-e89edd46) all matched receipt and event-history digests;
one WORKSPACE_CIRCUIT_OPEN journal entry was present. The disposable key confers
no production authority.

Independent audit of the 264 production receipts found 33 HASH_MATCH,
231 UNVERIFIED, and 0 MISMATCH. All 231 UNVERIFIED receipts are legacy records
missing the `event_history_sha256` claim; all 231 still have a matching
`receipt_sha256` self-digest and an events.jsonl file, but their event history
has no persisted digest anchor. Their overall labels are 179 PROVEN, 43 FAILED,
and 9 UNVERIFIED; none carries requirement_evaluation or task acceptance, and
35 have an authority block. Disposition: retain all 231 in history as
audit-visible legacy receipts, do not promote them to trusted/PROVEN, and
exclude them from acceptance evidence. Among the 33 HASH_MATCH receipts, all
receipt and event digests match, 11 have overall PROVEN with evaluation PASS,
and 22 have overall UNVERIFIED with evaluation UNVERIFIED; none carries a
requirement_evaluation status or acceptance result. Hash match proves local
integrity only, not authorship, correctness, or acceptance.

The historical MAIN E2E script was copied to
`C:\Users\Letterblack\AppData\Local\Temp\opencode\let113-e2e-main-recheck-20261216T0310`
and rerun read-only without touching the archived evidence. Exact results:
client.main-gemini FAILED (url `http://127.0.0.1:8766/mcp`,
canonical_entry_count=0, auth_container_present=false);
client.main-opencode UNVERIFIED (config missing/unreadable);
client.main-cline UNVERIFIED (config missing/unreadable);
client.main-codex FAILED (url `https://agent.letterblack.net/mcp`,
canonical_entry_count=1, oauth_client_id_present=false,
forbidden_line_count=1); credentials.main_stale_config FAILED
(stale_config_count=2, files_checked=4); source.control_mount UNVERIFIED
(Oracle control indexing directory not discovered on Main). No client configs
were changed. The archived E2E RESULTS.jsonl/SUMMARY.md were not overwritten
(last archive write remains 2026-11-28T16:54:48Z). Mini and Oracle harnesses
were not rerun because the two referenced SSH keys
(`~/.ssh/birdeye_fleet` and
`~/Downloads/ssh-keyBirdeye_Gateway_Private.key`) are absent and no remote
mutation was authorized.

LET-113 remains open with all 12 original criteria retained. Circuit wiring and
isolated recovery are now tested, but proactive invocation for every failure,
production TaskOwnerEd25519 approval, independent production runtime acceptance,
and the historical E2E failures remain open. verify.py --refresh and verify.py
were rerun after this entry; the final Shared source SHA-256 is recorded in the
Desktop handoff. No commit, tag, push, or Oracle mutation was made.


## Phase 03 continuation — 2026-12-20

Completed: recovered original architecture, Dec 16 ground plan, Dec 18 agent-entry and reconciliation, historical assessment; inspected committed source and current canonical identity/diff. Prior acquisition failures: BirdEye MCP timeout, Desktop Commander registered device offline, local connector SSE probe HTTP 429; these are access-route observations, not proof of subsystem failure. GitHub source and Project Memory recovered independent branches. Current BirdEye access recovered: bird-20261220-121440-ea868cf5, receipt /srv/Birdeye_MCP/state/executions/bird-20261220-121440-ea868cf5/receipt.json, SHA f4bd38ea79e07ab3a674597caf6fa4ba8cd47f7448df63142a260701a6da7d91. Before/after diff hash 2f74731b4318d0de4395b3f85b1e41f0c585c8c3c95e32fdf741db596b237420, 55 preexisting paths unchanged. Remote master matched HEAD; index initially empty. All three documentation targets already modified; preserve preexisting edits separately from investigation addenda.

Disproved assumptions: execution_events table required; empty search implies failure; different component revisions imply drift; registration mandatory for all execution; old A09 indexing failure was test sequence (see historical correction); successful command implies accepted outcome. Rejected solutions: duplicate resolver/schema helper, new search scope/mount, blanket permission expansion, new controller, replacing ledger or receipt system. See CURRENT_STATUS.md RC-01–08 and ARCHITECTURE_CONTRACT.md reconciliation.

Open: isolated ledger tests (unrelated success, associated success, failed/partial, replay, completion/publication and continuation persisted states); deployed loaded-source parity; state root /srv/Birdeye_MCP/state vs current/state resolver/env and consumers; positive eligible workspace search; Command Runner stage timings; GPT-K effective configuration; agent-entry delivery and recovery; WireGuard/IKEv2/SMB/SSH consumer and recovery provenance. Preserve all original requirements. No production code changes, restart or deployment authorized. Documentation commit is not runtime acceptance. Verify retrieval after synchronization; do not claim success from Git alone.


## Oracle recovery, watcher fix & isolated ledger verification — 2026-12-20 UTC

Continues from `e036312f55e2e075edaa7487904382e83f66da15`.

- **Completed:** 2 GiB `/swapfile` + `vm.swappiness=10` active and persisted (`/etc/fstab`, `/etc/sysctl.d/99-birdeye-swap.conf`); `source/indexing/birdeye_watcher.py` patched with stat dedup + O(1) `_memory_root()` watermark check (`+40/-2` refined); `birdeye-mcp.service` restarted (`PID 111584`, ready 12s).
- **Live verified (post-restart):** `birdeye_status` `WORKING` (`0.01s`); `workspace_identity` `main`/`mini` `WORKING`; `workspace_run(main, ["hostname"])` `ALLOW` / `Letterblack` (`bird-20261220-133426-b5be7d9a`, `receipt-c07d5ae155f74ad8a46df756e3d8dd5a`); `workspace_run(mini, ["hostname"])` `ALLOW` / `LetterBlack_Min` (`bird-20261220-133444-9caca7ac`, `receipt-e4f0b801e664481d886f7f18f2a927ce`); MINI Session 0 `WNetAddConnection2W` UNC `rc=0`; both receipts ingested by watcher with only 1 `project_ledger.sqlite3` upsert and `16.0%` CPU / `143.7 MiB` RSS.
- **Isolated tests:** `pytest` `33 passed` (projection/generation/receipt-binding) + `29 passed` (`test_project_ledger.py`); isolated temp-dir matrix proved `requirement_status=None` same-task success prematurely clears `contract-verification` owed items and allows `publication_gate` to return `ready`, while `complete_task` independently still rejects (`contract_requirements_unverified`).
- **Open / unverified:** `publication_gate` / `record_execution` fix (separate production approval); `eye_database` >5 MiB handling for `project_ledger.sqlite3` (plus `source_stamp` drift `c23ebb13...` vs `a03c0042...`); registering canonical repo `docs/` for `knowledge_route`/`birdeye_search`; sustained multi-day Oracle memory monitoring; split state-root consolidation (`state/` vs `current/state/`). Note: earlier connector timeouts/HTTP 429/Banner timeouts had multiple causes (OOM thrashing on Oracle + access-route issues); do not collapse them into one cause.

## Capability-level continuation evidence — 2026-12-20 UTC (14:04–14:16)

See CURRENT_STATUS.md dated capability baseline continuation for new observations and exact receipts. Reused original architecture Plan/02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md and Project Memory Dec 7/16/18 records; original complete-clone/universal-preflight direction superseded by independent-product and discretionary-inspection corrections. Reconciled public connected client and active board counts (47 top-level, LBE nested operation schema discrepancy). GitHub exact e036312 and watcher commit 7857e94 independently present. Current source tested from canonical Oracle checkout; active provider started before later edits. GPT-local requested host route returned MCP SSE HTTP 429; existing governed BirdEye Oracle execution succeeded instead. Do not infer target failure from connector error.

Changes in this continuation only: tests/test_project_ledger.py one undefined fixture field (38 passed); source/mcp/mcp_server.py status-preserving envelope + tests/test_http_mcp_server.py; agent.py unique atomic temporary file and explicit search failure + tests/test_indexed_search.py (isolated reproduction then 25 passed, 9 subtests). Byte-level targeted replacements preserve all other bytes of each file at time of edit. Concurrent independent investigation edits are observed; no claim of whole-tree preservation across sessions. No commit, deployment, restart, index rebuild, external write or paid model call for these corrections.

Outstanding: complete per-operation source-to-runtime coverage (including valid inspect/hash, skills lock/fetch lifecycle, image outputs, LLM generation, Linear write authorization, loop exclusion and downstream consumers), current agent-entry delivery and task-relevant canonical documentation retrieval, board rendered status and transitions, session-source runtime/config reconciliation, live search correction acceptance, actual execution stage profiling, independent provider outage/restart/reboot tests and contract publication acceptance. Existing live evidence is partial, not universal completion. Preserve working paths; do not create duplicate authorities or restore retired/unconfigured dependencies just for green status.

Further positive/negative coverage (14:18–14:23 UTC): canonical AGENTS.md discoverability via read-only source, memory inspect and exact positive/negative hash, deliberate explicit-source confinement, LBE guard/evidence, independent sequence recovery. Source correction to existing MCP sequence status mapping verified by HTTP adapter regression and registered contract/scope/index tests: 79 passed + 9 subtests (bird-20261220-142234-de7e8fa2). No production restart; suite receipt overall REVIEW due overlapping dirty-tree changes, no new/removed paths. Refer CURRENT_STATUS.md additional probes. Remaining live acceptance and rendered board verification remain open.

### 2026-12-20 — rendered Control Center and final baseline checkpoint

Authenticated owner Control Center overview and MCP Tools panel rendered at https://agent.letterblack.net/apps/birdeye-control, 18:29:53 UAE (14:29:53 UTC): Oracle Online; 47 live registry entries; 5 configured roots; 0 indexed skills, UNCONFIGURED; workspace generation 0/0; Memory projection 3596/3597, ISSUE (lag one); MAIN/MINI indexing EXCLUDED; mini2 and mini-brew-rebuild unavailable at reported paths; memory workspace root PARTIAL, no completed index. The Tools panel showed 47 of 47 registered, not 47 verified workflows. Connected-browser DNS failure differed from successful cloud-browser access. No network changes. Board transitions and per-operation functional acceptance remain unverified.

Linear get LET-150 succeeded (exec_a04e37397da44b22850aec72ac97c232); issue describes historical observations/owner direction, not current defect proof; writes disabled. Isolated skills/EYES/locking regression 30 passed (bird-20261220-142451-a883c125), concurrent working-tree change observed, not full content-level preservation proof.

Active runtime predates targeted source corrections; deployment and runtime retest outstanding. No restart, rebuild, paid generation, publication or new commit/push during this session. Existing documentation commit e036312f55e2e075edaa7487904382e83f66da15 verified in canonical and remote lineage. Outstanding: agent-entry context delivery, session ingestion/identity resolution, skills source authority, model dependency, image generation/delivery, live ledger/loop mutation verification, board transition tests and complete per-operation acceptance. No artificial production task records or charges.
