# BirdEye local completion status

BirdEye is being consolidated as a standalone local application. Oracle,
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

- Active checkout is G:/Shared_server_Main/BirdEye, also mapped as Z. HEAD
  47a9c7f has staged, unstaged and untracked work. One worktree, one local
  branch, no stash. Remote services were not contacted. No merge or retirement
  was necessary. The pre-existing Git index was preserved. Review the staged
  deletions alongside restored working files before committing anything.
- The former Test directory, 426 verified duplicate LBE build files and
  historical instructions moved to G:/BirdEye-Recovery/MAIN-20261215 outside
  the checkout. All 630 Test manifest entries matched after relocation.
  The separate adaptive skills ZIP was left unopened for installation and
  unchanged. No cloud or MINI work is part of this acceptance.
- See [architecture](../ARCHITECTURE_CONTRACT.md) and [startup](../README.md#start-here).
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

On LETTERBLACK, revision 47a9c7f, the checkout at `G:/Shared_server_Main/BirdEye`
and its mapping `Z:` were treated as one working tree. The 26 pre-existing staged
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
