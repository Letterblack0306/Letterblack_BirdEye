# BirdEye current status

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
recovery/verification material and is not a second runtime. LBE Guard Inspector
is included locally under `lbe_system/`. Workspace selection requires an
enabled BirdEye root; profile signal reads and guard corroboration use
BirdEye's `inspect_file`, while indexed evidence search uses
`search_workspace`. Five LBE MCP tools are registered, and Control Center
Diagnostics reads LBE status through the existing modular API. The historical
LBE memory archive is read-only and does not become current workspace
authority. No Oracle fallback or separate LBE service is required.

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
