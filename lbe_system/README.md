# LBE on BirdEye (local)

BirdEye now carries the LBE Guard Inspector source package, its governance and
tooling, contracts, rules, tests, documentation, examples, schemas, and design
assets under `lbe_system/source`. Its local MCP adapter uses BirdEye's existing
workspace configuration and search/index authority; it does not create another
workspace index or route work to Oracle.

The original blueprint's 20 documents are preserved as
`source/docs/LEGACY_01_...` through `LEGACY_20_...`; its three JSON examples are
under `source/docs/EXAMPLE_*.json`, and all five requested schemas are under
`source/schemas/`. `source/docs/REFERENCE_MANIFEST.json` records these current
paths. The LBE PDF is included at `source/LBE_AGENT_WALL.pdf`.

## Workflow

1. Use an enabled workspace ID for LBE governance. An existing absolute local
   directory outside registered roots supports host diagnostics through
   `workspace_run` and `workspace_run_sequence` without registration or indexing.
   Use independent authorized host tools for arbitrary shell and file operations.
   Registered roots retain their policy even when selected by absolute path.
2. Call `lbe_workspace_profile` with that registered root ID. LBE profiles only
   approved project signals, using BirdEye's governed file inspection, then
   selects the corresponding approved guard catalog.
3. Call `lbe_evidence_search` to build an evidence package. LBE's injected
   read-only search callback calls BirdEye's canonical `search_workspace`;
   current files remain separately verified as workspace evidence.
4. Call `lbe_guard_run` with a guard returned by the profile's catalog. The
   runner only inspects the selected BirdEye workspace and returns the rule
   result, evidence package, validation evidence, and verdict.
5. Call `lbe_memory_search` to retrieve preserved MINI LBE memory. Results keep
   their original validation state, source path/hash, authority, and workspace
   identity. Verified records are returned by default; `validation_status`
   supports explicit unverified, stale, contradicted, superseded, or all-record
   retrieval.

`lbe_status` reports the package, configured roots, local transport boundary,
and archive integrity metadata. BirdEye Control Center's Diagnostics view
surfaces this status and the historical-memory record counts. The five operations of the `lbe` MCP tool are read-only.
The Oracle snapshot contains historical memory records and source counts only.
Registered command receipts include selected guard IDs and project signal hashes.
These are advisory context. A guard verdict requires an actual guard run.
Remote historical references are attached on Oracle separately from the receipt.

## Authority and provenance

- BirdEye `config.json` remains the only source of active workspace roots.
- BirdEye `governance.json` remains the active filesystem read policy and
  enforcement authority. LBE guard selection does not grant filesystem access.
- The MINI implementation gate and workspace lock are preserved in
  `source-reference/mini-governance`; they are historical reference data and are
  not active BirdEye gates.
- The read-only projection in `state/lbe/source-workspace.db` contains 16
  historical MINI records (13 verified and 3 unverified). The 83,670 source
  index entries remain on MINI. The active projection and original snapshot
  have separate hashes in `source-manifest.json`.
- LBE's optional external BirdEye HTTP adapter now accepts loopback URLs only
  and has no Oracle fallback. Its standalone evidence endpoint defaults to
  `127.0.0.1:8767`, separate from BirdEye's local HTTP service.

The package remains local. No Oracle service or remote endpoint is required for
the integrated BirdEye workflow.

## Local validation

The Cline worker requires Node.js 22 or newer. From
`source/lbe_guard_inspector/runtime/cline_worker`, restore its locked runtime
dependencies with `npm ci --ignore-scripts --no-audit --no-fund` before running
the complete LBE test suite.
