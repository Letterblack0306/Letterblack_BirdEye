# Recovered BirdEye V1.2 Workspace Manifest

**Recorded:** 2026-12-15T18:28:55+04:00
**Machine:** LETTERBLACK
**Evidence:** Supplied `Pasted text(20261207-113921).txt` and
`birdeye-coding-master-surroundings-20261205.log`

## Manifest integrity

| Property | Recovered value |
|---|---|
| Manifest version | `1.0.0` |
| Policy | `LB-WORKSPACE-GOVERNANCE-V1` |
| Total entries | 167 |
| Files | 86 |
| Directories | 81 |
| Implementation | `not_started` |
| Release | `not_created` |
| Runtime enforcement | `unverified` |

Each recovered entry declares `type`, `owner`, `purpose`, `dependencies`,
`entrypoint`, `classification`, `verification`, and file-integrity SHA-256
metadata where applicable.

The original raw JSON file and filesystem inventory were supplied as historical
evidence, but neither source is present in the active checkout or a configured
Downloads location. This record preserves the supplied structure and status;
it does not claim local hash verification of the unavailable source files.

## Recovered planned tree

```text
BirdEye_Workspace/
|
+-- .env.example
+-- .gitignore
+-- AGENTS.md
+-- BIRDEYE_IMPLEMENTATION.md
+-- GOVERNANCE_RULES.md
+-- WORKSPACE_MANIFEST.json
+-- 03_BIRDEYE_LOCAL_COMPLETION_AND_ORACLE_READINESS.md
+-- build.py
+-- verify.py
+-- policy.json
+-- pyproject.toml
|
+-- adapters/
|   +-- applications/
|   +-- authentication/
|   +-- filesystem/
|   +-- oracle/
|   +-- terminal/
|   +-- transport/
|   +-- windows/
|
+-- capabilities/
|   +-- discovery/
|   +-- evidence/
|   +-- execution/
|   +-- indexing/
|   +-- knowledge/
|   +-- memory/
|   +-- registration/
|   +-- skills/
|   +-- verification/
|   +-- workspace/
|
+-- dependencies/
|
+-- documentation/
|   +-- ARCHITECTURE.md
|   +-- CAPABILITIES.md
|   +-- DEPENDENCIES.md
|   +-- INDEXING.md
|   +-- INTEGRATION.md
|
+-- source/
|   +-- adapters/
|   +-- capabilities/
|   +-- configuration/
|   +-- core/
|   +-- evidence/
|   +-- indexing/
|   |   +-- checkpoints/
|   |   +-- content/
|   |   +-- journals/
|   |   +-- memory/
|   |   +-- projections/
|   |   +-- skills/
|   |   +-- workspace/
|   |   +-- sources.json
|   +-- knowledge/
|   +-- mcp/
|   +-- memory/
|   +-- skills/
|
+-- skills/
|   +-- architecture/
|   +-- dependency-resolution/
|   +-- failure-recovery/
|   +-- indexing/
|   +-- integration/
|   +-- maintenance/
|   +-- runtime-diagnostics/
|   +-- software-engineering/
|   +-- source-inspection/
|   +-- specialist-capabilities/
|   +-- testing/
|   +-- workspace-intelligence/
|
+-- runtime/
|
+-- Test/
|   +-- GOVERNANCE_RULES.md
|   +-- policy.json
|   +-- test_policy.py
|
+-- tests/
|   +-- test_stage0.py
|
+-- tools/
|   +-- copy_birdeye_files.py
|   +-- create_letterblack_workspace_governance.py
|   +-- python build_governance.py
|
+-- Plan/
|   +-- 01_LBE_UNIVERSAL_GOVERNANCE_AND_AGENT_EXECUTION.md
|   +-- 02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md
|   +-- 03_BIRDEYE_SOURCE_TO_TEST_CAPABILITY_MAP.md
|   +-- BIRDEYE_CONSOLIDATED_CODEX_INSTRUCTIONS.md
|   +-- BIRDEYE_IMPLEMENTATION.md
|   +-- BIRDEYE_LBE_AUDIT_RECOVERY.md
|   +-- BirdEye_Pre_Migration_Readiness_Plan.md
|   +-- Birdeye_architecture.pdf
|   +-- Birdeye_Indexing.pdf
|   +-- plans.pdf
|   +-- Motion Craft, Perceptual Science, and Evidence-First Governance for the BirdEye Pilot.md
|   |
|   +-- Letterblack UI Branding/
|       +-- README.md
|       +-- assets/
|       |   +-- letterblack-mark.svg
|       |   +-- icons/
|       |       +-- activity.svg
|       |       +-- connections.svg
|       |       +-- index.svg
|       |       +-- receipt.svg
|       |       +-- route.svg
|       |       +-- settings.svg
|       |       +-- sources.svg
|       |       +-- workspace.svg
|       +-- examples/
|       |   +-- letterblack-shell.html
|       +-- skills/
|           +-- letterblack-ui-system/
|           |   +-- SKILL.md
|           |   +-- references/
|           |       +-- birdeye-health-truth-2026-11-13.md
|           |       +-- brand-tokens.md
|           |       +-- component-patterns.md
|           |       +-- figma-component-patterns.md
|           |       +-- figma-methodology.md
|           |       +-- quality-gate.md
|           |       +-- svg-icon-system.md
|           +-- letterblack-workbench/
|               +-- SKILL.md
|               +-- references/
|                   +-- workbench-capabilities.md
|
+-- evidence/
    +-- pdf/
    |   +-- Check BirdEye MCP Reachability(1).pdf
    +-- history/
        +-- ARCHIVE_NOTES.md
        +-- RECOVERY_RECEIPT_2026-12-06.json
        +-- termina.log
        |
        +-- agent-routing-20261027/
        |   +-- manifest.json
        |
        +-- hygiene-20261028/
        |   +-- index-permissions.json
        |   +-- indexing-client.py.before
        |   +-- indexing-edit.json
        |   +-- main-index-task.xml
        |   +-- runtime-map.json
        |   +-- sources-edit.json
        |   +-- sources.json.before
        |
        +-- operations-20261031/
        |   +-- credential-cleanup/
        |   |   +-- manifest.json
        |   +-- empty-image-credential/
        |   |   +-- manifest.json
        |   +-- mini-only-firewall/
        |   |   +-- manifest.json
        |   +-- mini-only-ipv6-ssh/
        |   |   +-- manifest.json
        |   +-- mini-only-ssh/
        |       +-- manifest.json
        |
        +-- source-snapshots/
            +-- https-app-oauth-20261027/
            |   +-- control.py
            |   +-- nginx-origin.conf
            |   +-- sha256.json
            |
            +-- main-source-reconcile-20261029/
            |   +-- AGENT_ROUTING.md
            |   +-- ARCHITECTURE_CONTRACT.md
            |   +-- birdeye-mcp.service
            |   +-- change.json
            |   +-- control.py
            |   +-- o-drive.conf
            |   +-- README.md
            |   +-- sources.json
            |
            +-- oauth-callback-csp-20261027/
                +-- oauth_provider.py
                +-- sha256.json
```

## Reconciliation rules

- This manifest records a planned workspace, not the active implementation.
- Historical evidence files remain outside active runtime discovery.
- The later GitHub implementation must be reconciled structure-by-structure
  against this plan and subsequent approved changes.
- Runtime sources, databases, logs, receipts, state and owner-selected roots
  are not restored merely by matching a historical path.
- Oracle remains inactive until local completion and authorized Oracle readiness.
