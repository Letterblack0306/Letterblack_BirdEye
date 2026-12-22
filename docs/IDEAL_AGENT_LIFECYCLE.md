# BirdEye — Ideal Agent Lifecycle

The agent lifecycle is **intent-driven, evidence-led, adaptive and continuous**. BirdEye provides the intelligence, capabilities, execution coordination and evidence necessary for the agent to accomplish the user's objective—without imposing a rigid workflow on every request.

The agent owns reasoning and problem-solving. BirdEye owns its runtime capabilities, applicable enforcement decisions and execution records. LBE supports workspace intelligence, diagnosis and governance awareness.

---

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

---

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

---

## 3. Dynamic capability network

The agent accesses any relevant capability (Memory, EYES, Skills, Execution, Ledger, Evaluation, LBE) throughout its lifecycle as independently usable resources—without loading everything at startup or introducing a new orchestration service.

---

## 4. Agent landing experience

On connect, the agent receives:
- Server identity, actual availability and supported capabilities.
- Authenticated identity and applicable access scope.
- Concise operating instructions.
- Available systems, workspaces and discovery methods.
- Relevant unfinished work when continuing an existing task.

The MCP transport lifecycle remains independent of the job lifecycle; a disconnect does not terminate a persistent task.

---

## 5. Job approval and execution

For a substantive job:
1. User submits intent.
2. Agent understands scope and expected outcome; job card created when applicable.
3. **User approves the job once.**
4. Agent investigates, executes, tests and corrects within agreed scope without re-asking for routine tools, retries or corrective attempts.
5. Actual outcome is independently verified, producing the final job receipt and completion.

New approval is requested only when a proposed action materially exceeds the agreed scope or requires a genuine additional permission. Existing contract-acceptance mechanisms must be reconciled with single job approval rather than introducing extra signatures merely because configuration fields are absent.

---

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

---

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

---

## 8. Agent handoff and resume

A continuity record includes original intent, current scope, previous decisions, changed files, verified effects, failed attempts, outstanding requirements, execution receipts and the next meaningful action. The receiving agent independently assesses that context; historical instructions are evidence and guidance, not an obligation to repeat an obsolete approach.

---

## 9. Operating principle

**Observe broadly. Enforce selectively. Execute adaptively. Verify conclusively.**

- **Dynamic:** Capability selection, investigation, reasoning, recovery and implementation.
- **Deterministic:** Identity, actual access decisions, receipt integrity and persistent state.
- **Persistent:** Task continuity, evidence, requirements and useful historical intelligence.
- **Independent:** Agent judgment, specialist capabilities and unrelated execution journeys.

---

## 10. Command Tool and execution ownership

- The Command Tool (`workspace_run`, `workspace_run_sequence`) is an independently usable BirdEye execution capability.
- Agents dynamically select it for investigation, implementation, testing, debugging and recovery.
- Execution resolves the actual machine (Oracle, MAIN, MINI), workspace and applicable boundaries, determining actual effects rather than relying on coarse tool blacklists.
- Every relevant execution produces correlated runtime evidence through the shared receipt and ledger ownership path.
- The Command Tool does not control agent reasoning or replace other execution capabilities.

---

## 11. Test environment and integration lifecycle

Effect-driven flow when an operation can mutate live service behaviour, persistent state, packaging or shared UI:

1. **Canonical workspace** — Inspect actual source, runtime and dependencies.
2. **Isolated test environment** — Reproduce, investigate, implement and retest in an isolated temp state root / port / venv without mutating production state.
3. **Test acceptance** — Verify the correction, relevant regressions and proof that production state remained unaffected.
4. **Canonical integration** — Integrate the verified correction without unrelated changes.
5. **Installed runtime acceptance** — Verify actual behaviour in the intended installed environment.
6. **Test cleanup** — Remove temporary artifacts and preserve evidence.

**Effect-driven isolation rule:** Select isolation based on actual potential side effects, not rigid file categories. Operations with no live-runtime or persistent-state side effects (read-only inspection, isolated-fixture unit tests, non-runtime docs) run directly in the canonical workspace; operations that can alter live services, persistent state DBs, packaging or shared UI are verified in an isolated test environment first, proving production state remains unaffected before canonical integration and live runtime acceptance.

**Existing references (MINI `C:\Agents-Memory-Tool-v6-integration`):**
- Application-specific PTY/visual runbook acceptance harness: `Design_User\Letterblack LBE — Terminal Interface\Build\acceptance\` (`runbook_gate.py`, `visual_acceptance.py`, `headless_check.py`).
- General isolated candidate-package verification: `verify_clean_install.py` and `tools/lbe_product_integration.ps1`.

Do not invent another test framework or force isolated environments for trivial read-only operations.

---

## 12. Receipt lifecycle

Receipts establish evidence throughout the journey—not merely at completion—as **typed event kinds and correlated fields inside the existing `ExecutionHistory` and `ProjectLedger` (`ledger_events`) infrastructure** (never separate receipt engines):

| Event / record kind | Purpose |
| --- | --- |
| Job agreement | Intent, scope and agreed outcome |
| Decision | Applicable `ALLOW` / `DENY` |
| Execution | Actual command, target, result and effects |
| Test evidence | Reproduction, correction and regression results |
| Integration evidence | Accepted changes integrated into canonical source |
| Runtime evidence | Actual installed behaviour |
| Evaluation | Evidence compared against requirements |
| Completion | Verified overall job outcome |
| Publication | Applicable release or publication effect |

---

## 13. Gate placement and recovery

Always-on runtime boundaries are distinct from conditional transition gates so gates never become a mandatory sequential preflight:

- **Always-on runtime boundaries:**
  - *Execution* — Actual access and action scope.
  - *Receipt integrity* — Evidence authenticity and consistency.
- **Conditional / scoped gates (applied only when that transition occurs):**
  - *Test acceptance* — Integration of tested corrections.
  - *Runtime acceptance* — Actual installed functionality.
  - *Completion* — Original job requirements.
  - *Publication* — Specific publication operation (verified across task, workspace, artifact and destination boundaries).

A failed gate must identify the unmet requirement and support investigation, correction and retesting. It must never terminate unrelated work or block recovery actions.

---

## 14. Continuous handoff and ownership

Handoff is available throughout the lifecycle—during investigation, testing, integration, recovery and runtime verification. The receiving agent recovers job identity, approval scope, test environment state, completed operations, receipts, unresolved requirements and next meaningful action, reconciling uncertain effects before repeating mutations without repeated approval.

Canonical ownership and evidence resolution must allow every continuity reference to resolve to durable state across local and remote (Oracle / MAIN / MINI) execution without blindly collapsing legitimate machine-local storage.

---

## 15. Behavioural invariants & non-implication rules

### Behavioural invariants
1. **No investigation without resolution:** A recoverable failure remains active work; diagnosis must lead to corrective execution and retesting within existing scope.
2. **Test success ≠ product success:** Isolated candidate acceptance, canonical integration and installed runtime acceptance are distinct outcomes.
3. **Evidence ≠ acceptance:** Execution evidence and exit code 0 cannot independently establish job acceptance.
4. **Durable handoff references:** Continuity records must resolve to actual durable receipts/state, not descriptive summaries alone.
5. **No hidden mandatory prerequisites:** Every enforced prerequisite must correspond to a demonstrated dependency or applicable boundary.

### Non-implication state-transition rules

| Observed event | Must NOT imply |
| --- | --- |
| `ALLOW` | Execution succeeded |
| Execution failed | `DENY` |
| Exit code `0` | Requirement accepted |
| Receipt verified | User objective achieved |
| Zero owed items | Job accepted |
| Test passed | Installed product working |
| Session disconnected | Job completed |
| Capability advertised | Capability operational |
| Index available | Intelligence current |
| Publication denied | Unrelated development prohibited |
| Historical failure retrieved | Permanent restriction created |

---

## 16. Preserved architectural constraints

- **Oracle-first provider:** Oracle (`/srv/Birdeye_MCP/current`) is the canonical provider; MAIN and MINI retain independent execution environments and machine-local state.
- **Independent products:** BirdEye, original LBE and Brew remain independently functional with no mandatory cross-product runtime dependency.
- **Registration separation:** Machine, project, capability, task and client registration are independent; registering one never implicitly registers or permits another.
- **Intent-triggered indexing & user-controlled config:** Configuration owners control roots, systems and skills; indexing does not silently expand scope.
- **Dynamic identity resolution:** Never hardcode assumed paths, ports, OSes, endpoints or dependencies.
- **Existing implementation recovery & exclusions:** Recover existing functionality before replacing it; preserve the LoopTool migration exclusion unless explicitly revised; keep embedded LBE runtime enforcement distinct from optional agent-facing inspection.

*Status: Target operating model and architectural contract. Live code, active gates and runtime observations establish current implementation status.*
