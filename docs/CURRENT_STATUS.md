# BirdEye current status


## Current Oracle governance reconciliation — 2026-12-18 UTC

Canonical source: `/srv/Birdeye_MCP/current`, Git HEAD
`a51f4d07b9bdd7d58c2861ed6f477cd56d9fa91b` with intentionally retained working-tree changes.
Oracle is the provider; MAIN and MINI are execution endpoints. This record supersedes
conflicting historic local-stabilization status below, without deleting that history.

| Scope | Observed result |
| --- | --- |
| Oracle HTTP MCP | WORKING; existing service restarted, PID 72942; 47 tools; existing optional auth unchanged |
| MCP first contact | WORKING; a fresh initialization returned corrected agent instructions and live tool list |
| Governance/ledger | WORKING for verified cases; task-specific summary/full/publication use one readiness decision; blank/unknown IDs reject readiness; original requirements and receipt correlations preserved |
| Authorized execution | WORKING; an unregistered, permitted local temporary path produced a verified filesystem effect; no artificial ledger/preflight prerequisite |
| MAIN | WORKING for the tested remote command, verified machine Letterblack; hostname returned exit code 0 and Oracle recorded the receipt |
| Execution-tracking closure | WORKING; receipt `bird-20261218-202749-c9f04179`, completion event `8f3e6268-d7d5-4f35-b6f0-cf97806fcefe`; summary/full/publication agree, acceptance NOT_APPLICABLE and outcome_accepted false |
| Full BirdEye regression | 362 passed, one platform-specific skip, zero failures; isolated fixture with matching immutable installed source |
| FreeLLMAPI | NOT WORKING; managed runtime absent at its configured installation location; live tool returns connection refused |
| Live owner-signed task | Not accepted in production; signed artifact acceptance and wrong-scope rejection verified with isolated owner-signature fixtures; existing real trust anchor/signatures absent; no authorization provisioned or invented |
| MINI | Not exercised in this reconciliation; no dependency introduced |

The authority model remains unchanged: independent BirdEye, original LBE and Brew;
agent-owned reasoning; actual workspace policy enforced; task acceptance distinct from
execution and publication. A stable request tracking identity preserves valid owner
approval across a retry, but changing arguments cannot reuse that approval. Ledger
connections now close deterministically and same-process access is serialized per
canonical ledger path. Remote receipt ingestion retries transient SQLite contention
without repeating the remote command; a verified existing MAIN receipt was recovered
without rerun before the final clean MAIN test.

The installation file and SQLite backups are under
`/home/ubuntu/.local/state/birdeye-maintenance/` (cutovers
`20261218T201114Z` and `20261218T202604Z`). No live credentials, host configuration,
existing historical ledger rows, or unrelated product state were replaced.
The isolated test result is not proof of every external provider or user's
unrelated project acceptance. GitHub publication was not requested or performed.

## Historical status snapshots


**Status date:** 2026-10-02

This document separates repository truth from machine-local/runtime observations. Re-check current GitHub and runtime state before treating it as a permanent status ledger.

## Canonical repository position

At the start of this documentation update, GitHub `main` was:

```text
f8fd4eaecbad911f1baf8466779d6df9dd17e2b8
```

That commit merged PR #19. Recent integrated work:

| Area | Evidence | Classification |
| --- | --- | --- |
| Read-only live SHA-256 verification | PR #16 merged; MCP JSON-RPC acceptance exercised match, mismatch, >5 MB, missing path, and no generation mutation | RUNTIME_PROVEN |
| Dirty-checkout reconciliation | PR #18 merged; tracked source/config reconciled while unrelated untracked artifacts were preserved | PROVEN |
| Root-filtered search without query-time reconciliation | PR #19 merged after bounded A/B investigation | PROVEN |
| Watch/root indexing model | Current committed source plus `BIRDEYE_WATCH.md` | IMPLEMENTED / documented by component |
| Opt-in system-access contract | PR #17 remains open and is not part of `main` | DOCUMENTED, not integrated |

## Local runtime observations

The following observations describe the machine used during 2026-10-01/02 acceptance; they are not automatically GitHub-main implementation truth.

The installed launcher resolved at `C:\Users\prave\.letterblack\bin\birdeye.cmd`. The persistent User PATH contained that directory. The launcher initially depended on a nonexistent global `python` command; the machine exposed `C:\Windows\py.exe`, and the installed launcher was corrected to use the available Python launcher.

The user successfully ran `birdeye access open` and received `Access tunnel opened.` A separate authorized session invoked the installed launcher and observed `Access tunnel: open`. The user later ran `birdeye access close`, and the closed state was externally observable.

| Claim | Classification |
| --- | --- |
| Installed `birdeye.cmd` launcher executes on that machine | RUNTIME_PROVEN |
| `access open/status/close` control-state lifecycle executes | RUNTIME_PROVEN |
| OPEN/CLOSED state is observable from a separate authorized session | RUNTIME_PROVEN |
| 30-minute idle-expiry logic exists in the reported local CLI implementation | IMPLEMENTED / partial runtime evidence |
| System command is denied through BirdEye while CLOSED | UNVERIFIED |
| System command executes through BirdEye while OPEN | UNVERIFIED |
| System execution produces required BirdEye receipt/journal | UNVERIFIED |
| Restart/reboot always returns system access to CLOSED | UNVERIFIED |
| System executor is local-only with no unintended network surface | UNVERIFIED |

Do not collapse the last five rows into "tunnel works". The control-state CLI and actual system executor are different proof boundaries.

## Source/runtime divergence

A local report identified a `birdeye.py` CLI implementation in a local commit, but `birdeye.py` was not present on GitHub `main` when this documentation branch was created. The installed/local access CLI therefore must not be represented as committed mainline functionality until its source is reconciled through GitHub.

PR #17 documents the intended system-access contract but remains open and is based on an older mainline position. Its text is useful as a contract; its open state is not implementation proof.

## Preserved local artifacts

During the earlier BirdEye reconciliation, tracked changes were reconciled without deleting unrelated untracked/local artifacts. Those artifacts were intentionally left unclassified rather than treated as repository debt. Future cleanup must identify ownership and purpose before deletion or integration.

## Next system-access acceptance boundary

```text
CLOSED
-> attempt harmless command through BirdEye system executor
-> authoritative denial
-> local user opens access
-> repeat the same BirdEye operation
-> command executes
-> execution receipt/journal is observable
-> user closes access
-> same operation is denied again
```

This must use BirdEye's own system-execution surface. Success through an independent remote-control product does not prove BirdEye's executor.

## 2026-12-14 local LBE integration reconciliation

The repository root is the canonical local BirdEye implementation; `Test/` is
recovery/verification material and is not a second runtime. BirdEye, original
LBE, and Brew are independent products. BirdEye exposes one optional `lbe` MCP
tool whose operations adapt BirdEye-owned inspection capabilities. Agents
choose whether to invoke them; they are not prerequisites for ordinary actions.
Workspace selection requires an enabled BirdEye root; profile signal reads and
guard corroboration use BirdEye's `inspect_file`, while indexed evidence search
uses `search_workspace`. The historical memory archive is read-only and is not
current workspace authority. No separate LBE or Brew service is required.

**Classification:** IMPLEMENTED. On the Main PC, `python -m pytest -q tests/test_lbe_integration.py` returned **5 passed in 0.69s** at `2026-12-14T17:31:45.713+04:00`. This is focused source/test evidence, not a live-service acceptance claim; the runtime was not started for this check.
## 2026-12-15 MAIN reconciliation

The recovery directory has been moved outside the working checkout.
Follow the [architecture contract](../ARCHITECTURE_CONTRACT.md), [startup
procedure](../README.md#start-here) and [current local evidence](LOCAL_COMPLETION_STATUS.md).
Earlier remote deployment notes describe historical work.


## Phase 01–03 investigation reconciliation — 2026-12-20

Evidence boundaries: prior committed source 84d339353fc606c74818ed0ceb4564b522be4e83; canonical Oracle HEAD a51f4d07b9bdd7d58c2861ed6f477cd56d9fa91b, dirty 55 paths, master and origin/master matched at 12:14 UTC (bird-20261220-121440-ea868cf5). Working tree differs from committed source; loaded process parity remains unverified. 47 advertised tools are not 47 accepted capabilities; historical assessment 44 definitions/26 available/18 unavailable is not current catalog.

RC-01: observational ipconfig/PowerShell classified modify (receipt-799aea124ec143a5b4c4dbb1221ee4bb); old classifier fallback source explains candidate; current git ls-remote also classified modify despite read-only purpose. RC-02: non-Git receipts bind command/host/output, not universal unchanged filesystem. RC-03: historical SSH_TRANSPORT_UNAVAILABLE/TimeoutExpired intermittent; later MAIN/MINI successful; cause unresolved. RC-04: embedded LBE and BirdEye revision lineage distinct; no proven deployment drift. RC-05: indexed receipt search hit could not be opened due configured-root boundary; trace ownership, do not weaken boundary. RC-06: historical FreeLLMAPI connection refused; child runtime availability separate from core. RC-07: health, execution, receipt integrity and acceptance distinct by design. RC-08: desktop/image orchestrator and Linear adapter policy differ; contract conformity unresolved.

Latest audit supplied by owner reports seven independently verified receipts, separate state locations supported, execution_events table assumption disproved, MAIN/MINI reached, both configured live-search directories empty, execution-tracking versus contract acceptance worked for inspected records. Underlying seven receipt IDs not supplied here; not universal acceptance. Do not add schema helpers, receipt resolver or empty-scope changes absent demonstrated need. Historical MAIN/MINI receipts bird-20261217-212646-1aa49e9f and bird-20261217-212724-04e60beb. Prior VPN observation bird-20261220-101059-3b5484ce: native IKEv2 all-user Birdeye Oracle PPP, machine certificate, RasMan, scheduled rasdial auto-connect, routes 10.78.0.0/24 and 10.0.0.0/8; server provenance and actual consumers/recovery unverified.

Ledger candidate: source/core/project_ledger.py record_execution at old revision lines 502–567 resolves all open execution/contract verification owed items on successful execution including requirement_status None. Current working-tree diff retains broad resolution and adds tracking completion/NOT_APPLICABLE normalization. Isolated persisted-state tests pending; not confirmed deployed defect. Old complete_task lines 830–941 independently rejects unverified contract requirements and validates acceptance; publication consequence unproven. Preserve safeguards. No production repair authorized.


## Oracle infrastructure recovery & watcher stabilization — 2026-12-20 UTC

Continues from `e036312f55e2e075edaa7487904382e83f66da15` without modifying prior history.

- **OOM history (confirmed, 6 kills):** `letterblack-oracle` (`VM.Standard.E2.1.Micro`, 952 MiB RAM, 0 B prior swap) OOM-killed `birdeye-mcp.service` (`python -m http_mcp_server`) at 428–499 MiB anon-rss on Dec 17 (`11:57`, `12:00`, `12:03`, `12:11`), Dec 19 (`18:47`), and Dec 20 (`12:13:01 UTC`, also killing `systemd-journald` and stalling Samba with `smbd_add_connection => NT_STATUS_UNSUCCESSFUL`). Load spiked to `96–101` and OCI metrics stalled after `10:15 UTC`.
- **Stabilization applied:** Added reversible 2 GiB `/swapfile` (`ext4`, `0600`, `root:root`, persisted in `/etc/fstab`; backup `/etc/fstab.bak-20261220`) and `vm.swappiness=10` (`/etc/sysctl.d/99-birdeye-swap.conf`). Swap cushions spikes; it does not eliminate underlying memory usage. Active Codex (`codex app-server` used by MINI Remote SSH), Caddy, Samba, strongSwan IKEv2, SSH and `oracle-cloud-agent` preserved.
- **Watcher root cause & targeted fix (`source/indexing/birdeye_watcher.py`):** During active agent traffic (12:14–12:20 UTC), `project_ledger.sqlite3` (6.8 MiB > 5 MiB `eye_database` `max_bytes`) returned `hash_status='too_large', sha256=None`, bumping no canonical generation (`3566`). Yet `_IndexHandler` ran unconditionally with no stat coalescing and invoked `project_pending_changes("memory")` (~2.70s CPU / +9.3 MiB peak RSS per event, walking 1,264 files; `_memory_source_plan` alone took 1.12s). Added `(st_size, st_mtime_ns)` duplicate-event coalescing and an O(1) SQLite watermark + `_memory_root()` remote-source check (0.0028s). Post-restart (`PID 111584`): health ready in 12s, idle cgroup 162.7 MiB, during dual MAIN+MINI governed execution CPU dropped from 59.6–69.4% to 16.0%, RSS 143.7 MiB, peak cgroup 292.1 MiB. Note: `eye_database.record_file_event()` 5 MiB cap remains an open incremental-ingestion question for `project_ledger.sqlite3`.
- **SMB / session behavior (no Samba restart):** `smbstatus` confirmed encrypted `SMB3_11` (`AES-128-GCM`) for both `10.78.0.11` (MAIN, `main`) and `10.78.0.10` (MINI, `mini`). MINI's `BirdEye MINI Startup` task (Interactive Session 1) recovered `\mini` SMB and reverse tunnel `127.0.0.1:22011` at `12:14:58 UTC`. Key-auth SSH (Session 0) lacks persisted credentials (`HKCU:\Network\O` `UserName: 0`; `CredWriteW` returns Win32 `1312 ERROR_NO_SUCH_LOGON_SESSION`). Verified authenticated UNC in MINI Session 0 via `WNetAddConnection2W` (`rc=0`, no password in argv/logs) reading `docs/CURRENT_STATUS.md` and `config/config.json`. `AllowInsecureGuestAuth` warning (Event `31018`) noted on MINI.
- **Tunnels & topology:** `config/config.json` routes `main-host` directly to `10.78.0.11:22` over IKEv2 VPN and `mini-host-oracle` to `127.0.0.1:22011`. Reverse tunnel port `22010` for MAIN is **not** configured in current architecture and was intentionally not recreated.
- **State roots & schema (verified read-only):** `BIRDEYE_STATE_ROOT=/srv/Birdeye_MCP/state` receives live `executions/` (507+ dirs), `auth.sqlite3`, `workspace_journal.jsonl`; `/srv/Birdeye_MCP/current/state/` holds `workspace.db` (218 MiB), `project_ledger.sqlite3` (6.5 MiB; tables `tasks=1236`, `owed_items=340`, `ledger_events=3462`, `publication_receipts=22`), `project_ledger.jsonl` (5.2 MiB), `plans.sqlite3`. `eye_Databa/eye_memory_query_01.db` (379 MiB, 54,064 embeddings/FTS5 rows). Split state root is observed; `state/project_ledger.sqlite3` (104 KiB, Dec 18) is stale relative to `current/state/project_ledger.sqlite3`.
- **Isolated owed-item behavioral verification:** Against a temp dir (zero live mutation), `test_project_ledger.py` passed `29/29`; `test_eye_database_generation.py`, `test_birdeye_projection.py`, `test_requirement_receipt_binding.py` passed `33/33`. Custom matrix confirmed: failed execution keeps open owed items (`2`); `UNVERIFIED` adds `contract-verification` (`3`); same-task success with `requirement_status=None` prematurely resolves all 3 owed items (`0`); `complete_task()` independently still blocks (`contract_requirements_unverified`), **but `publication_gate(target=...)` returned `{'ok': True, 'status': 'ready', 'reason': 'all owed items resolved'}`** — confirmed real publication-gate gap. Cross-task isolation held (`1` open).
- **Discoverability check:** Live `knowledge_route` returned `no knowledge root configured`; `birdeye_search("CURRENT_STATUS.md")` returned historical pasted `memory/Docs/...` copies, not canonical repo `docs/`; `memory_search` returned historical records, not `e036312`. Canonical repo docs are discoverable via Git/filesystem, not yet via BirdEye `knowledge_route`/EYES workspace query.
- **Disproven / rejected:** Samba restart unnecessary; MAIN port `22010` obsolete; `codex app-server` is actively consumed by MINI Remote SSH (not idle bloat); `execution_events` table assumption remains disproven; blank `cmdkey` in SSH Session 0 did not imply Session 1 lacked SMB access.

## Capability baseline continuation — 2026-12-20 UTC (14:04–14:16 observations)

This supplements, not replaces, the prior infrastructure and Phase 03 evidence. Canonical HEAD and GitHub master independently verified at 7857e942459f505e5defd5a484e7736cf9c1e4d8; original documentation commit e036312f55e2e075edaa7487904382e83f66da15 is remotely present and a local ancestor. Concurrent investigation edits observed; do not reset or infer exact loaded revision from HEAD. Service PID 111584 started 13:32:56 UTC, before current ledger, MCP and query-source edits (bird-20261220-141221-04ee6462). No restart or deployment in this continuation.

- Inventory: connected client 47 tool definitions; live /health 47 and /control/api/snapshot 47 (bird-20261220-140642-f9e53d46). Counts are discovery only. Embedded LBE reports 8 operations including audit (exec_e20bec3d0ffd425c8a42c253ace471db) while connected lbe enum omits audit. Source revision c8d9bc1c7811118888704faee457d0610125aa1e is embedded component lineage, not provider drift. Profile/context for MAIN returned insufficient_evidence (exec_1e9fde908d6b448c881cfdc8010fe072; exec_67b893ceeb774c21a8d024cc03ef7db8); foundation guards only, no evidence that project features are absent.
- Workspace identity: MAIN Letterblack via main-host and MINI LetterBlack_Min via mini-host-oracle verified (exec_2b4777991986408eb79e3663d1dcf125; exec_4d910e07c1fe46959720eb10f416a513), not full remote workload acceptance. mini2 and mini-brew-rebuild unavailable under observed root config; local_projects empty is not proof of absent machine projects. Oracle runner identity receipt bird-20261220-140423-7d4bfbbe. Separate state roots both contain ledger, receipts and journal; service BIRDEYE_STATE_ROOT=/srv/Birdeye_MCP/state while memory source paths point at current/state.
- Memory: search, recall, conversation, timeline, message, related and source provenance exercised on historical receipt conversation execution-birdeye-20261216-path-index-receipt. Memory sources reported 54,068 rows; configured Oracle/MAIN/MINI session entries unresolved despite registered machines. Fresh source resolver independently classifies oracle local, main and mini remote, bogus identity unresolved (bird-20261220-141242-17395936). Runtime/source mismatch remains open; no continuous ingestion or fresh task retrieval acceptance. Project Memory plans source READY is source registration, not verified synchronization.
- Skills: effective root null, zero files and query/catalog return empty; /control/api/snapshot reports UNCONFIGURED, MCP status response formerly WORKING (exec_8912ee506dae4771a807e435b06fdb95). /srv/Birdeye_MCP/Skills contains TASK_PROGRESS.md only. Do not assume a required gallery source or add a replacement root without owner-source reconciliation. knowledge_route/read both no knowledge root configured (exec_e2b8759daad04ee8bb3a967db70c632b; exec_d7327240be75475789b227f55b8e1220); user retirement decision governs applicability, not historical GPT-K restoration.
- EYES retirement report: workspace generation 0/0, memory 3574/3574, skills UNCONFIGURED; retirement not ready; deterministic rebuild, incremental CRUD, hash reuse, projection parity/replay/restart/concurrency/full regression not proven by this report (exec_e646891627eb43b99d45d61713da1766). No activation/rebuild performed.
- Linear read list/search succeed (exec_5c1fd34a8dad43c6a8105b453ee518aa; exec_88c7f6f4d4564caa945a9e047567187e), credential configured, write disabled, status alone not remote auth proof. LLM status connection refused (exec_731e373126f1460295a52b211d30aac8), models missing FreeLLMAPI DB (exec_7e683b8c895b4f2d9cddd7f97cd753fc). No paid generation or external writes. Loop list empty and unknown ID returns LOOP_NOT_FOUND; historical Dec 6 exclusion remains; exposure is a reconciliation question not authorization to delete data.
- Confirmed search race: live birdeye_search failed replacing shared last_search.json.tmp yet returned WORKING (exec_40cbcc32e0af49468f5fff33ac592ca0). Isolated two-writer barrier reproduced identical FileNotFoundError (bird-20261220-141518-ddf74acd). Existing agent.write_json now uses per-writer UUID temp + atomic replacement/cleanup; failed search explicitly ok=false; existing test_indexed_search.py regressions added (bird-20261220-141551-8d6e7fe0). Source tests 25 passed + 9 subtests (bird-20261220-141606-1e497b11). Not deployed/live retested.
- Confirmed status masking cause: _add_contract_receipt overwrote explicit domain states with WORKING on ok=true. Kept existing envelope and preserved known functional states in source/mcp/mcp_server.py; focused existing HTTP test asserts repeat normalization preserves states (bird-20261220-140941-de17ab78). 16 passed + 9 subtests (bird-20261220-140949-5c5c9c45; concurrent dirty hash changed, no introduced/removed paths); subsequent 25-test run unchanged. Source correction not loaded in active process yet.
- Owed-item prior broad resolution finding superseded at current dirty-source layer only: record_execution now resolves contract-verification rows using exact satisfied requirement IDs; unrelated success no longer clears both fixture obligations, partial verification clears only matching requirement, publication/completion remain blocked for unresolved contract. Existing test had undefined initial_id before actual receipt identity assignment; removed only premature fixture key (bird-20261220-140602-90d6a0a1). Original suite 37 pass/1 NameError; focused rerun 38 pass (bird-20261220-140609-bcd2c532). No production ledger test mutation; loaded-runtime behavior remains unverified.
- Board: source/control/control_center_api.py collect_snapshot -> /control/api/snapshot -> ui/control_center.js toolsView; catalog is registrations plus schema, explicitly warns that registration is not independent success. Snapshot served HTTP 200; not a complete per-capability functional-state board. Browser navigation to existing Caddy route https://agent.letterblack.net/apps/birdeye-control failed ERR_NAME_NOT_RESOLVED in this client. Rendered view/refresh transitions remain unverified; no second dashboard or status registry created.

### Further capability probes — 14:18–14:23 UTC

- Agent entry now includes canonical documentation pointers and explicit GPT-K retirement in AGENTS.md lines 72–79 (bird-20261220-141818-cbfffea0). Correct disposition for unconfigured knowledge_route/read: RETIRED for obsolete GPT-K retrieval dependency; existing advertised operations are historical/exposure reconciliation, not a reason to add a root. Fresh direct read confirmed new addenda; automatic task-specific client delivery remains unverified.
- MAIN/MINI live scope directories independently verified empty; mini2 nonexistent at configured local path (bird-20261220-141837-585cc772). Positive memory inspect returned existing README first 8 lines and matching file SHA (exec_209c8f2868924ea1ba67960ea63f4aa1). Hash denied for container file because eye_database._source_for deliberately selects explicit indexed sources, not parent container, and excludes non-indexed roots (exec_37d1143a46aa4624a7de117005a0cb9d; bird-20261220-141916-2cd4fed8). Positive configured receipt hash independently matched; incorrect digest yielded match=false, not a failed hash operation (exec_b7848765996746ada6de3544ea083da8; exec_a8de47be9ae24d049deec75da17622b1). Do not widen access for the parent-root denial.
- LBE guard generic.index_present returns rule failed for zero indexed files but workspace verdict INSUFFICIENT_EVIDENCE; evidence operation reports missing current/indexed records, not universal noncompliance (exec_dfaa7589c4174f099d72f490543b527e; exec_a38921781d8540bb835add84e26063b0).
- Governed sequence live receipt bird-20261220-141945-18e1eea5: identity exit 0, intentionally failing isolated command exit 7, explicitly independent pwd exit 0. Correct independent continuation and aggregate receipt FAIL, but MCP status WORKING despite sequence_status failed. Existing MCP transport envelope now translates native sequence status only when not overridden by applicable acceptance; no bridge policy changes. Source edit bird-20261220-142109-61506a80, focused HTTP regression test corrected to exercise actual adapter bird-20261220-142226-9c42d11b. Final affected suites 79 passed + 9 subtests (bird-20261220-142234-de7e8fa2). Concurrent diff hash changed with no introduced/removed paths; source tests not proof of loaded-service acceptance.

### 2026-12-20 — rendered Control Center and final baseline checkpoint

Authenticated owner Control Center overview and MCP Tools panel rendered at https://agent.letterblack.net/apps/birdeye-control, 18:29:53 UAE (14:29:53 UTC): Oracle Online; 47 live registry entries; 5 configured roots; 0 indexed skills, UNCONFIGURED; workspace generation 0/0; Memory projection 3596/3597, ISSUE (lag one); MAIN/MINI indexing EXCLUDED; mini2 and mini-brew-rebuild unavailable at reported paths; memory workspace root PARTIAL, no completed index. The Tools panel showed 47 of 47 registered, not 47 verified workflows. Connected-browser DNS failure differed from successful cloud-browser access. No network changes. Board transitions and per-operation functional acceptance remain unverified.

Linear get LET-150 succeeded (exec_a04e37397da44b22850aec72ac97c232); issue describes historical observations/owner direction, not current defect proof; writes disabled. Isolated skills/EYES/locking regression 30 passed (bird-20261220-142451-a883c125), concurrent working-tree change observed, not full content-level preservation proof.

Active runtime predates targeted source corrections; deployment and runtime retest outstanding. No restart, rebuild, paid generation, publication or new commit/push during this session. Existing documentation commit e036312f55e2e075edaa7487904382e83f66da15 verified in canonical and remote lineage. Outstanding: agent-entry context delivery, session ingestion/identity resolution, skills source authority, model dependency, image generation/delivery, live ledger/loop mutation verification, board transition tests and complete per-operation acceptance. No artificial production task records or charges.

## 2026-12-20 UTC — Session 3 integration readiness checkpoint (HOLD reload)

Recovery task: `bird-eye-original-architecture-recovery-20261220`. Session 3 scope is capability exposure, transport, target routing, browser/control-center and coordinated runtime acceptance; no ledger/index algorithm changes. Canonical HEAD `7857e942459f505e5defd5a484e7736cf9c1e4d8`; 68 pre-existing changed paths at entry. Oracle service PID 137565, active since 15:50:27 UTC, working directory `/srv/Birdeye_MCP/current`, systemd unit `birdeye-mcp.service`; observed via bird-20261220-214705-e61c0db7. Source edits postdate process start. Do not infer loaded-source parity from HEAD.

- Direct connected LBE capability discovery returns eight operations (exec_9a03c73bba0143d194289ecb055ab0bc). Although this chat's advertised enum omits audit, a direct audit call with workspace/intent succeeded (exec_f8390186fabb42efa4c517b53ee160be). Fresh HTTP initialization/list/call against the active Oracle listener advertises all eight, accepts audit, rejects an invalid operation, and lists 47 tools (bird-20261220-214942-71f007b4). Divergence is the agent-facing imported schema, not the live backend handler; connector registration/cache ownership remains unproven. No re-registration or restart justified to repair the enum alone.
- Live HTTP LBE annotations readOnlyHint=false/destructiveHint=true, while saved http_mcp_server.py already includes lbe in read-only set, SHA256 4644c081d01d35ee197c5bf7cc61ab98d0b1068f1032452668221599260d69aa. Session 3 changed only the canonical LBE description to include audit (bird-20261220-215225-1672e2de; source/mcp/mcp_server.py before 1dc34e43cf19993e06b28de3500e4415197e63326b91f5bff078b01f38fac7d3, after 510ad5e4dee8a1dc5adddd5069dd74cd93737a1673e7ed9802a54e8249197bc6). Focused HTTP + LBE regression: 17 passed, 9 subtests passed, unchanged diff-state hash a85da23c862cfef262f4eade065a3ea37ddb022029c3d18a0731afe4a5105ed1 (bird-20261220-215256-354f2243). Source-tested, not deployed.
- MAIN/MINI identities verified independently (exec_085e020e691d4dc6a25863c123df8b69; exec_e875a4024ff843b58bd96b0ca54032ae). MAIN command initially SSH_TRANSPORT_UNAVAILABLE/TimeoutExpired (exec_455155dd812b4276b32a96da31a655b1); configured TCP22 reachable (bird-20261220-215327-48404b9f); lightweight same-target hostname retry returned Letterblack (bird-20261220-215424-c41a1eed). MINI command returned LetterBlack_Min, UNC workspace and local Python (bird-20261220-215142-1ab3986a). Unknown workspace rejected rather than silently routed (exec_ac68e3796a534e5db321c2b15b3cc093). No intentional disconnect or full isolation test.
- LBE status, profile, context, evidence, guard and memory all exercised: exec_b9aa767130b641f0a6886436273131be, exec_9059f0ad37b0495ea67bcd5b02935d27, exec_8098b6b1b1344f90bb81d9f4ededdbb8, exec_97cf05a2467e44dc8e5f776ffc926066, exec_7c8b425e07e748e498affdf3db7296e8, exec_0b6558fa0d8843129d92b5efff9b2981. MAIN evidence/guard reports missing evidence and INSUFFICIENT_EVIDENCE, not universal compliance failure. Historical memory snapshot remains historical; depth/freshness unresolved.
- Control Center HTML, JS/CSS, session, snapshot and apps status HTTP 200; snapshot exposes actual host/tools/roots/eyes/config domains (bird-20261220-214942-71f007b4). Current browser and model probes fail independently; FreeLLMAPI connection refused (exec_6aa28f3eb32c4405849b60463191f4bb). Oracle MCP operations remained available. Browser adapter source uses retired relay at 127.0.0.1:7726 exclusively, not advertised in active tool list; browser snapshot reports URLError (bird-20261220-215327-48404b9f; bird-20261220-215454-a8945eaa). Do not restore retired relay or assume separate Browser Agent absent. Need existing non-relay owner and functional route; interactive Control Center verification pending. Empty local_projects is no proof projects absent (exec_f2dd104a0ef74c95a4c6c7c6c992b734).
- Latest task digest (exec_730b74d4deda49ab935bde566918b4dc) shows 243 executions, 3 open obligations, two unverified recorded requirements, publication false; concurrent Session 1 work continues. No acceptance closure or fabricated owner signature. Sessions 1/2 must explicitly hand off readiness/source hashes, active changes and independent domain tests before coordinated reload. Session 3 will check active process, source hashes and existing supervisor/rollback, then repeat fresh HTTP and native connector operations, annotations, target paths, negative cases and independent optional failure after reload. No reload, commit, push, publication, duplicate service, additional registration or new infrastructure performed.

## 2026-12-21 UAE — recurring-failure recovery verification checkpoint

Existing recovery task: `bird-eye-original-architecture-recovery-20261220`. Canonical Oracle HEAD is unchanged. Source repair receipt `bird-20261220-224939-f9077d91`: execution-tracking obligations now require a successful evidenced rerun of the same argv on the same workspace, rather than unrelated same-task success; remote desktop CLI propagates functional failure as a nonzero exit status; the caller-requirement regression exercises the actual agent-facing workspace_run route again. Contract requirement acceptance safeguards were not relaxed. Focused regression: 10 passed (`bird-20261220-224948-ab05b8a9`); broader ledger, execution, desktop, HTTP tests: 115 passed plus 9 subtests (`bird-20261220-225021-096b4a5e`); EYES/watcher/indexing/memory baseline 33 passed (`bird-20261220-225321-be5ac169`).

Runtime acceptance is **not established**: the existing process was still PID 137565 and the Python read-only probe remained classified modify (`bird-20261220-225250-464f41bc`). Coordinate handoff and reload before repeating the same runtime checks. No manual obligation closure or publication. MAIN SSH probe returned SSH_TRANSPORT_UNAVAILABLE; its configured direct TCP22 endpoint was reachable, as was MINI's configured Oracle loopback endpoint; the MINI local hostname was not resolvable on Oracle (`bird-20261220-225311-8c43e146`). This is not evidence for a new tunnel or DNS registration. Original Browser Agent remains on hold (LET-140 historical decision); investigate standard browser/computer-use without restoring the relay. Skills domain remains unconfigured; three new untracked SKILL.md files under current/Skills coexist with the previously observed shared /srv/Birdeye_MCP/Skills location. Confirm intended curated source ownership before moving files or configuring a root. Retain existing architecture and all unresolved functional criteria.
