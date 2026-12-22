# Execution route map and LBE dispatch ownership

> **Historical implementation snapshot:** The route findings below describe
> earlier source revisions and do not define BirdEye's current product
> architecture. The December 13 independent-products decision makes reused
> LBE-derived code a BirdEye-owned implementation; agents may use the `lbe`
> inspection tool but do not require it as a universal preflight. Original LBE
> and Brew are not separate BirdEye runtime dependencies. Verify current source
> before relying on the historical “sole authority” or Stage 0C conclusions.

Stage 0B deliverable: every execution route in the current tree, its owner, and
whether the LBE clone authorizes it. Evidence is source at `bedfb68` plus the
dispatch change recorded at the bottom. No route is listed without a file and a
line reference.

## What the clone actually provides

`lbe_system/source/lbe_guard_inspector/runtime/` is the embedded clone. Its
governing entry point is `tool_orchestration.GovernedToolOrchestrator.invoke`
(`tool_orchestration.py:423`), which in order:

1. returns a cached receipt for a repeated `operation_id` (`:442`),
2. refuses a `tool_id` that is not in the `ToolRegistry` (`:452`),
3. validates required arguments against the `ToolSpec` (`:463`),
4. calls `resolve_authorization` and refuses `DENY` (`:487`) and `ESCALATE` (`:496`),
5. only then runs the registered handler (`:509`),
6. attaches a `ToolReceipt` with `receipt_id`, status, authorization and error code.

Before this change BirdEye imported **only** `mode_controller` and
`authorization_resolver` (`workspace_bridge.py:723`, `:724` pre-change) and called
the resolver itself. Steps 2, 3, 5 and 6 never ran. That is the concrete meaning of
"workspace execution bypassed universal dispatch": the clone supplied a verdict
function, not a dispatcher, so nothing tied an authorization decision to the
process that followed it.

## Routes, owner, and enforcement

| Route | Entry | Executes via | Authorized by clone orchestrator |
|---|---|---|---|
| `workspace_run` | `mcp_server.py:530` → `workspace_bridge.run_command` | `_execute_argv` | **Yes, now** |
| `workspace_run_sequence` | `mcp_server.py:550` → `workspace_bridge.run_sequence` | `_execute_argv` per step | **Yes, now, per step** |
| Diagnostic bridge | `workspace_bridge_server.py:111` → `workspace_bridge.execute` | `_workspace_process` | **Yes, now** |
| `lbe_guard_run` | `mcp_server.py:395` → `lbe_system.integration` | clone-native | Yes, already clone-native |
| `desktop_action` | `desktop_surface.py` | desktop API | **No.** No LBE reference in the module (0 matches) |
| `image_generate` | `image_generation.py` | image engine | **No.** One incidental reference at `:41` only |
| `image_deliver` | `image_delivery.py` | delivery | **No.** 0 matches |
| Browser Relay | `browser_mcp.py`, `browser_tool.py` | relay process | **No.** 0 matches each |
| Remote/SSH execution | `remote_transport.py`, `machine_ssh_target.py` | SSH channel | **No.** One reference at `remote_transport.py:94` only |

## What changed

`workspace_bridge._governed_execute` is now the single execution choke point.

- `_authority_inputs` derives only facts from the registered root: mode, required
  capability, `explicitly_forbidden`, `intent_scope_conflict`, `destructive`. It
  no longer decides authority, so BirdEye cannot hold a second opinion.
- `_governed_execute` registers `workspace.inspect` or `workspace.modify` as a
  `ToolSpec`, builds a `ToolExecutionContext`, invokes the orchestrator, and maps
  the `ToolReceipt` to BirdEye's `authority` block (`dispatch`,
  `tool_id`, `receipt_id`, `status`, `error_code`).
- The subprocess runner is passed as the handler closure. A denied or escalated
  request therefore cannot reach a process, because the handler is never called.
- `_authority_gate` is deleted. There is no second authorization path left.
- `_append_journal` now records `receipt_id`, so `LBE_DENY` and `LBE_ESCALATE`
  entries are auditable rather than anonymous.

Test evidence: `tests/test_workspace_run.py` keeps asserting `decision == "ALLOW"`,
`authority == "embedded-lbe"`, the `LBE_DENY` / `LBE_ESCALATE` / `LBE_ALLOW`
classifications, and that a denied command creates no file. Full suite **200
passed** after the change.

## Stage 0C: exact blockers, with the prerequisite for each

These are technical, not policy labels. Each one states what is missing, why the
current design cannot supply it, and what would have to exist.

**B1 — No process-lifetime orchestrator, so escalation cannot be approved.**
`GovernedToolOrchestrator` stores receipts and original requests in instance
dictionaries (`tool_orchestration.py:436`, `:437`). `_governed_execute` builds one
per call, so an `ESCALATE` from call N is unreachable by call N+1 and
`approval_granted=True` can never be matched to the escalated request
(`:444`-`:448`). Prerequisite: a process-lifetime orchestrator keyed by workspace,
or durable receipt persistence keyed by `operation_id`. Until one exists,
escalation terminates a task instead of opening an approval loop.

**B2 — Four execution surfaces are outside the registry.**
`desktop_action`, `image_generate`, `image_deliver`, Browser Relay and remote/SSH
execution have no `ToolSpec` and no handler in any registry (see table). Making
them register is not a refactor of BirdEye: the clone needs a registry that spans
processes, because the browser relay and image engine are separate processes.
Prerequisite: a shared registry or an orchestrator served over the existing
loopback transport, plus a `ToolSpec` per surface. "Sole authority" is unprovable
until then, and the current claim is limited to workspace execution.

**B3 — Command policy and the clone's catalog disagree on purpose.**
`governance.json.allowed_commands` lets the owner permit arbitrary argv, and
`workspace_bridge._command_allowed` enforces that list before dispatch. The clone
deliberately rejects that model: `GOVERNANCE_FIELD_CONSUMPTION["allowed_commands"]`
is marked `superseded_by_registered_catalog` with the note "arbitrary command
allowlists intentionally inactive"
(`governed_coding.py:85`-`:88`), and `_REGISTERED_PROCESS_COMMANDS` is a closed
three-entry dict (`:58`). The change here resolves it one way: the owner's policy
remains BirdEye's pre-filter, and the clone authorizes and receipts the dispatch.
That is a real semantic decision, not a bug fix, and it needs owner ratification.
The alternative is to narrow `workspace_run` to a registered catalog only.

**B4 — Machine-aware routing remains absent.** A root record has no machine owner
(`control_center_api.py:927`), so `workspace_run` can only resolve locally.
`remote_transport.py` and `machine_ssh_target.py` can reach a machine, but no route
binds a workspace to one. Prerequisite: a `machine` field on each root, a resolver
from root to connection, and a dispatch path that sends the `ToolSpec` invocation
over the remote transport. This is the largest of the four and is not started.
