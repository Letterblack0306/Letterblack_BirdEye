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
