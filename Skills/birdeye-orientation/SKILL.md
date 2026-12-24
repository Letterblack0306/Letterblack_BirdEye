---
name: birdeye-orientation
description: Pre-MCP orientation for Letterblack BirdEye. Explains Oracle/Main/Mini topology, tool-domain ownership, the 3-call landing sequence, authority boundaries, and known connector quirks so agents navigate BirdEye accurately on their first call.
---

# BirdEye Orientation

BirdEye is an evidence, indexing, and governed execution gateway—not a workflow controller or reasoning agent. You retain reasoning and execution authority; BirdEye supplies current state, historical context, procedural skills, and durable receipts.

## 1. Topology & Workspace Rules
- **Oracle** (`/srv/Birdeye_MCP/current`): Control plane owning global indexing (`EYES`), the `Skills` store, `ProjectLedger`, `Memory`, and HTTP/MCP routing (`https://agent.letterblack.net/mcp`).
- **Main & Mini**: Machine-specific execution targets reached via approved machine-qualified workspace IDs.
- **No hardcoded paths or aliases:** Do not assume a bare `mini` alias or static drive mappings (`O:`, `C:\MCP Local`). Resolve active roots via `birdeye_roots` when unsure.

## 2. Domain Map (Which Tool Owns What)
- **Health & Topology:** `birdeye_status`, `birdeye_roots`, `revision_status`, `workspace_identity`
- **Governance & Capability Discovery:** `lbe` (`status`, `capabilities`, `context`, `profile`, `evidence`, `guard`, `memory`, `audit`)
- **Code & File Inspection:** `birdeye_search`, `birdeye_inspect`, `birdeye_verify_hash`
- **Execution & Receipts:** `workspace_run`, `workspace_run_sequence`, `workspace_command_history`
- **Task Continuity & Proof:** `ledger_status`, `ledger_record`, `ledger_owed`, `ledger_complete`, `publication_gate`
- **Historical Context:** `memory_recall`, `memory_search`, `memory_timeline`, `memory_conversation`, `memory_sources`
- **On-Demand Skills:** `skills` (`catalog`, `query`, `fetch`, `resolve`, `fetch_locked`, `resource`, `check_drift`, `relock`, `complete_task`, `status`)
- **Browser / Desktop Relay:** `remote_control`, `loop_list`, `loop_get`, `loop_register`, `loop_update`, `loop_remove`

## 3. First-Landing Sequence (3 Calls)
1. **`birdeye_status()`** — Confirm runtime health, domain readiness, and loaded revision.
2. **`ledger_status(task_id="<id>")`** — Recover existing intent, requirements, open obligations, and prior execution receipts before starting work.
3. **`birdeye_roots()` or `skills(operation="query", query="<topic>")`** — Only when the task needs a workspace target or a specific procedural method.

## 4. Operating Invariants
- **Curated knowledge is not authority:** `skills` and `memory` carry `curated_knowledge_non_truth`. They inform decisions; they never grant execution authority or override a live `DENY`.
- **Dynamic skill selection:** Retrieve only the skill relevant to the *current* step. Switch skills mid-task when the problem changes (e.g., debugging → `sqlite-wal-safe-operations` → `testing-validation`).
- **Revision parity before writes:** Compare `birdeye_status` (loaded runtime revision) against `revision_status` (canonical Git HEAD) before editing so evidence binds to a known revision.
- **No false completion:** Exit code `0` or a passing command does not close a task. Keep tasks `OPEN` with explicit `needs` until verified receipts and required `consumer.acceptance` are recorded.
- **Final verdicts are `WORKING` or `NOT WORKING` only:** Never leave a checked item as `UNVERIFIED` or `PARTIALLY VERIFIED` as a final answer. If an issue is fixable, fix and retest it; if genuinely unfixable or externally blocked, mark it `NOT WORKING` only with runner receipts proving the actions taken, options tried (minimum 2 distinct routes), and exact cause. A verified receipt can close independently while separate unfixed features remain `NOT WORKING`.
- **Repair in place:** Fix the authoritative owner directly. Do not create `_old`, `.bak`, `copy`, or parallel controllers/ledgers.

## 5. Known Connector Fallback
- If `skills(operation="fetch", rel="<path>")` returns an empty payload through a remote connector, read the indexed file directly via `workspace_run` under `/srv/Birdeye_MCP/current/Skills/<path>` and verify its SHA-256 against the catalog/query hash.
