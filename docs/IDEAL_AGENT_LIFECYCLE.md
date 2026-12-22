# BirdEye — Ideal Agent Lifecycle

The agent lifecycle should be **intent-driven, evidence-led, adaptive and continuous**. BirdEye provides the intelligence, capabilities, execution coordination and evidence necessary for the agent to accomplish the user's objective—without imposing a rigid workflow on every request.

The agent owns reasoning and problem-solving. BirdEye owns its runtime capabilities, applicable enforcement decisions and execution records. LBE supports workspace intelligence, diagnosis and governance awareness.

## 1. Complete lifecycle

1. **Landing & identity** — Connect, establish identity, discover available capabilities.
2. **Understand intent** — Identify the objective, requirements, constraints and expected outcome.
3. **Retrieve relevant intelligence** — Source, workspace, memory, previous decisions, skills and known failures.
4. **Reason & select capabilities** — Investigate causes, evaluate dependencies and choose a suitable execution route.
   - *Question / investigation:* Answer or investigate directly. No artificial job contract.
   - *Implementation / job:* Maintain task identity, scope and acceptance requirements.
5. **Continuous execution loop** — Continue until the objective is verified or a genuine external dependency requires intervention.
6. **End-to-end verification** — Compare actual effects against the original user intent.
7. **Completion & evidence** — Record results, reconcile outstanding requirements and produce the job receipt.
8. **Continuity & learning** — Preserve useful decisions, corrections and resumable state.

This is a logical lifecycle, not a mandatory sequence of tool calls. Simple requests bypass unnecessary stages; complex tasks revisit any stage when new evidence changes the situation.

## 2. Responsibility of each existing component

| Component | Responsibility | Must not become |
| --- | --- | --- |
| Agent | Reasoning, decisions, investigation, execution strategy and correction | A passive instruction follower |
| BirdEye MCP | Capability discovery, routing, execution and runtime evidence | A second reasoning agent |
| LBE | Workspace intelligence, context, governance awareness and diagnosis | A mandatory supervisor for every action |
| EYES | Source indexing, search and retrieval | An execution authority |
| Memory | Historical decisions, failures, corrections and continuity | A collection of permanent restrictions |
| Skills | Relevant procedures, domain knowledge and technical guidance | Mandatory prerequisites |
| Project Ledger | Job identity, ownership, requirements, execution and completion records | A task generator for every command |
| Evaluation | Compare actual results against expected outcomes | A success label based on exit codes |
| Linear | Track genuine defects and outstanding work | A prerequisite for ordinary execution |
| Control Center | Configuration, visibility, management and user intervention | A second execution engine |

## 3. Dynamic capability network

The agent accesses any relevant capability (Memory, EYES, Skills, Execution, Ledger, Evaluation, LBE) throughout its lifecycle as independently usable resources—without loading everything at startup or introducing a new orchestration service.

## 4. Agent landing experience

On connect, the agent receives:
- Server identity, actual availability and supported capabilities.
- Authenticated identity and applicable access scope.
- Concise operating instructions.
- Available systems, workspaces and discovery methods.
- Relevant unfinished work when continuing an existing task.

The MCP transport lifecycle remains independent of the job lifecycle; a disconnect does not terminate a persistent task.

## 5. Job approval and execution

For a substantive job:
1. User submits intent.
2. Agent understands scope and expected outcome; job card created when applicable.
3. **User approves the job once.**
4. Agent investigates, executes, tests and corrects within agreed scope without re-asking for routine tools/retries.
5. Actual outcome is independently verified, producing the final job receipt and completion.

New approval is requested only when a proposed action materially exceeds the agreed scope or requires a genuine additional permission.

## 6. Failure and recovery lifecycle

| Condition | Expected agent behaviour |
| --- | --- |
| Tool unavailable | Discover another suitable capability. |
| Invalid arguments | Inspect the schema, correct and retry. |
| Network failure | Diagnose connectivity and retry where appropriate. |
| Incorrect implementation | Investigate the cause, correct and retest. |
| Test failure | Identify the underlying defect rather than reporting failure alone. |
| Missing evidence | Retrieve or reproduce the evidence. |
| Actual DENY | Respect the boundary; continue unaffected work. |
| Unknown execution outcome | Reconcile actual state before repeating a mutation. |
| Agent disconnects | Preserve task identity and resume from verified state. |
| Genuine external dependency | Record the exact dependency and remaining work. |

Failure triggers investigation, not automatic termination. A circuit breaker protects against repeated harmful or futile execution without blocking diagnosis, corrective work or unrelated operations.

## 7. Separate lifecycle states

Permission, capability health, execution, evidence, task state, acceptance and publication must remain independent and never overwrite each other:

| State dimension | Values |
| --- | --- |
| Access decision | `ALLOW`, `DENY` |
| Capability health | `READY`, `DEGRADED`, `UNAVAILABLE` |
| Execution | `RUNNING`, `SUCCEEDED`, `FAILED`, `INTERRUPTED` |
| Evidence | `PROVEN`, `UNVERIFIED`, `FAILED` |
| Task | `IN_PROGRESS`, `WAITING`, `COMPLETED`, `CANCELLED` |
| Acceptance | `VERIFIED`, `NOT VERIFIED` |
| Publication | `READY`, `NOT READY`, `NOT APPLICABLE` |

## 8. Agent handoff and resume

A continuity record includes original intent, current scope, previous decisions, changed files, verified effects, failed attempts, outstanding requirements, execution receipts and the next meaningful action. The receiving agent independently assesses that context.

## 9. Operating principle

**Observe broadly. Enforce selectively. Execute adaptively. Verify conclusively.**

- **Dynamic:** Capability selection, investigation, reasoning, recovery and implementation.
- **Deterministic:** Identity, actual access decisions, receipt integrity and persistent state.
- **Persistent:** Task continuity, evidence, requirements and useful historical intelligence.
- **Independent:** Agent judgment, specialist capabilities and unrelated execution journeys.
