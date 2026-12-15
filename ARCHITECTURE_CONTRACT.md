# BirdEye on MAIN

This is the authoritative architecture for local stabilization from 2026-12-15.
Git revision 47a9c7f preserves the earlier Oracle-only design. Cloud deployment
requires separate approval after local acceptance. No MINI dependency is required.

## Runtime and ownership

The root of this checkout on LETTERBLACK owns the implementation. Z is a
mapped view of G:/Shared_server_Main/BirdEye. Follow the [startup procedure](README.md#start-here).

- http_mcp_server.py serves loopback MCP and Control Center. mcp_server.py owns tool dispatch.
- app_gateway.py, control_center_api.py and control_modules implement the UI and registry. config.json stores local choices. Only explicitly enabled workspaces are eligible for commands.
- agent.py, the watcher and EYES own local indexing and retrieval. Memory is historical evidence. Skills are curated guidance. Neither grants execution rights.
- lbe_system/integration.py binds the embedded LBE package under lbe_system/source. workspace_bridge.py must obtain a decision before executing commands and preserve receipts. An audit decision does not isolate the OS.
- tests/ covers BirdEye. The embedded LBE package has a separate suite. Keep historical recovery material outside discovery, indexing and launch paths.

## Acceptance

Verify registration, scoped indexing, retrieval, Skills, Memory, UI, LBE decisions,
execution effects, receipts and restart persistence. Record failures in
[local status](docs/LOCAL_COMPLETION_STATUS.md). Freeze only a verified revision.
