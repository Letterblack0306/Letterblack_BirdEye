# LBE Universal Governance and Agent Execution Contract

**Stage 0A | 29 November 2026; owner direction updated 7 December 2026 | Status: proposed, not runtime-authorized**

> **Historical planning artifact:** Its BirdEye-as-clone-controller, universal
> LBE authorization, and mandatory LBE lifecycle requirements are superseded
> by the independent-products decision recorded in Project Memory on
> 2026-12-13 (record `2ad50b892a459b8cafc87447fb72c17027a8396ca06d7553be4fce53948ed9b1`).
> BirdEye owns its reused LBE-derived capabilities; agents choose when to use
> them. Original LBE and Brew are not BirdEye runtime dependencies. Follow the
> current [architecture contract](../docs/ARCHITECTURE_CONTRACT.md) and
> [governance routing](../docs/GOVERNANCE_RULE_ROUTING.md), not superseded
> requirements below.

## 1. Objective and authority
Establish one discipline-neutral governance contract for engineering, creative, research and automation agents. Govern actions, authority, resource use and acceptance without prescribing every reasoning or creative decision. The owner retains final integration and release control. BirdEye is master for task/workflow, capability catalog, and execution orchestration. BirdEye must contain the complete LBE CLI feature and tool set through its existing independent clone, and that clone governs all execution. A registered workspace ID bounds workspace operations and supplies the exact scope for intent-triggered indexing; it does not limit governance to registered paths. Do not add a separate guard or replace the clone with selected features. Make implementation changes only to cloned BirdEye items in the authorized Test workspace; do not modify the original LBE CLI or the separate PC indexer project. The agent-facing LBE audit service remains a distinct workspace-audit interface. Oracle is the central service provider; MAIN and MINI are independent consumers and execution environments, not subordinate copies of one machine. The Image Generation Engine remains independently owned.

This plan records the owner-directed full-feature clone and universal-governance target; it does not authorize execution or establish enforcement. The existing BirdEye clone owns the authorization and receipt lifecycle for all execution; the audit service remains a separate workspace-audit interface. Do not build a parallel guard, selectively reimplement the clone, or treat policy text as proof of enforcement.

An agent runtime or execution bridge, including the existing Cline
execution/result path, is a consumer interface and not an authority. Every
execution must preserve the existing clone's authorization, execution, and
receipt lifecycle. The Cline contract itself is an unresolved integration
dependency tracked in the companion tool-architecture document; do not infer
its schema or create a replacement runner.

## 2. Rule classification and decision authority
| Class | Treatment | Examples |
|---|---|---|
| Hard operational boundary | Deny at execution boundary; no agent override | Scope, machine ownership, credentials, protected assets, destructive actions, unauthorized network or production access |
| Mandatory task acceptance | Fail or unverified until evidence exists; changes require authorized contract revision | Deliverable format, approved brand invariants, functional requirements, mandatory tests |
| Overridable craft default | Allow documented rationale within authorized scope; review as required | Motion easing, pacing, design conventions, technical approach |
| Delegated decision | Agent chooses dynamically within scope and budget | Tool sequencing, experimentation, specialist selection, implementation technique |
| Human judgment | Explicit human decision when required; no automatic substitution | Subjective creative quality, brand sign-off, scope expansion, production cutover |

A policy denial cannot be bypassed by switching tools, models, terminals, providers, adapters or machines. Unknown authority fails closed for consequential execution; authorized read-only discovery can continue. Distinguish a capability being discoverable from permission to invoke it.

Within an already authorized job, ordinary in-scope actions default to
`ALLOW`; do not add a manual approval step for every capability call.
Protected boundaries, explicit policy denials, and scope expansion remain
gated. Read-only search, status, memory, and skill retrieval do not require
manual job registration. This does not authorize an agent to add workspace
roots: user registration of each project directory is a separate, explicit
scope decision.

### Governance decision rights

| Decision | Accountable authority | Agent's permitted role | Non-delegable limit |
|---|---|---|---|
| Authorization, denial and completion boundary | Existing BirdEye LBE clone for all execution; BirdEye owns task/workflow orchestration | Request and use an authorized capability | An agent, skill, tool or task brief cannot grant or widen authority |
| Task objective and in-scope acceptance | Task owner; resource owner for their assets | Clarify requirements and propose bounded plans | Scope expansion requires the existing authorization path |
| Project/workspace root registration | User/resource owner | May identify a candidate path and explain its scope | The user explicitly registers each project directory; no automatic root discovery, drive-wide scan, or parent/sibling expansion |
| Local machine, workspace and application state | Respective PC/resource owner | Operate only on the resolved, authorized target | Oracle availability does not transfer PC ownership |
| Capability implementation and service operation | Existing component owner (including Oracle/EYES where applicable) | Discover and invoke exposed interfaces | BirdEye services do not become governance authorities |
| Domain procedure and craft criteria | Approved specialist skill; human domain owner where required | Select a compatible skill and vary overridable technique | Skills cannot override operational boundaries or silently change their rubric |
| Objective outcome verification | Independent verifier using observable evidence | Supply evidence and address cited failures | Producer success text or confidence cannot certify its own outcome |
| Subjective creative acceptance | Creative Director or designated human | Present options and rationale | Automated metrics and model judges cannot replace required human sign-off |
| Policy changes, release and production transfer | Authorized policy owner and resource owner | Prepare a proposed change or verified release | Final integration remains owner-controlled |

When authority sources conflict, apply the verified authority for the
current phase and deny consequential execution if the active rule or owner
cannot be resolved. Preserve the existing clone's authorization model for
all execution. Reconcile actual dispatch rather than introducing a new
authorization layer. Workspace registration determines workspace scope and
does not exempt any other execution from governance.
Lower-level task instructions, skills and agent choices may narrow scope or
set craft defaults; they cannot widen a higher-level permission.

A mount event may refresh machine identity/profile and resolve paths for
already authorized, explicitly registered project roots. It is not consent
to discover or register additional roots, scan a drive, or begin indexing.
The user/resource owner retains the project-by-project registration decision.

## 3. Universal operating lifecycle
1. Understand objective, deliverable, constraints and acceptance; recover existing decisions and unresolved steps from authoritative records.
2. Inspect source, actual workspace identity, revision and runtime state; classify evidence freshness and uncertainty.
3. Discover capabilities and relevant skills dynamically; select the smallest justified approach; pin approved contract and skill versions.
4. Plan proportionately, including impact, dependencies, risk, recovery and acceptance. Use existing authorization flow for scope changes.
5. Execute only through authorized boundaries; record operation identity, target, parameters (redacted), start and actual commit outcome.
6. Observe effects independently from tool success messages. Distinguish verified facts, inference, failures and unknowns.
7. Diagnose failures, perform authorized correction and retest; preserve valid work and approved decisions.
8. Verify the final outcome against the locked acceptance contract; report evidence, residual gaps and any manual decisions. Persist concise handoff in existing memory/evidence systems.

Steps may be revisited as evidence changes; this is not a fixed tool-call script. A task does not restart merely because a session or agent changes.

### Continuous LBE lifecycle availability

LBE intelligence and applicable governance must remain available throughout
the full agent lifecycle, not only after a failure or boundary encounter.
Agents may use the existing LBE interface dynamically to establish current
truth and identify applicable constraints before consequential action.

| Lifecycle stage | LBE responsibility |
|---|---|
| Task initiation | Understand the objective, applicable workspace, requirements, rules and authority. |
| Investigation | Discover existing implementations, historical decisions, dependencies and relevant evidence. |
| Reasoning | Establish supported facts before decisions and distinguish source, runtime, plan and historical authority. |
| Planning | Identify applicable constraints, dependencies, risks and acceptance requirements before implementation. |
| Before execution | Apply existing capabilities and rules so ordinary and protected boundaries are known before acting. |
| During execution | Preserve the existing authorization, target, scope and receipt lifecycle for each operation. |
| After execution | Evaluate observed effects against requirements, independently where required. |
| Failure recovery | Supply relevant evidence, historical failure patterns and applicable correction rules. |
| Completion | Determine whether mandatory requirements have been satisfied; do not infer completion from tool success or producer claims. |

LBE provides intelligence and governance as two complementary responsibilities:

- **Intelligence:** discover, inspect, retrieve, understand, diagnose and
  establish truth; use throughout the lifecycle.
- **Governance:** resolve applicable rules, authorize operation boundaries,
  evaluate evidence and enforce the existing execution lifecycle.

This does not require a new task contract, manual approval, every guard, or
exhaustive investigation for every ordinary operation. Read-only discovery and
authorized in-scope work remain dynamic and non-blocking unless a protected
boundary or unknown authority requires escalation.

The objective is preventive intelligence, not reactive obstruction. Agents
retain independent reasoning and tool selection. LBE and BirdEye must expose
relevant knowledge, rules and constraints early, while preserving the existing
execution boundary and not allowing intelligence to bypass governance.

## 4. Controls against drift, repetition and sprawl
- Before rebuilding, retrieve prior attempts, accepted/rejected variants, existing implementation and current revision. Historical claims are context, not proof.
- Preserve approved parts of deliverables; target the rejected or failed portion. Full regeneration or broad refactor needs justified impact.
- Track failure signature, attempted remedy, actual result and changed hypothesis. After two materially identical failed remedies, require a revised evidence-backed hypothesis before another attempt; ordinary intentional retesting is allowed.
- Do not introduce a duplicate tool, service, agent, registry, memory store or index merely to evade a difficult repair. Prove capability gap and owner alignment first.
- Set task-specific iteration, time/compute and render budgets; use cheap structural checks before costly execution where applicable. Escalate at the authorized limit with choices: extend, revise scope, accept permitted exception or stop. Never convert a failed mandatory check to a pass to close a task.
- Retain user control over sensitive operations and approved scope. Avoid needless approvals within already authorized boundaries.

## 5. Enforcement and evidence
Reconcile the existing clone's registration, dispatch, and outcome behavior
with BirdEye's execution boundary. Verify real enforcement, not
merely markdown instructions or folder membership. Bind operations to
authorized identity, workspace, target, capability, scope and current policy
version. Validate both permitted and denied cases, including path traversal,
symlink escape, process spawning, network access, credentials and
unauthorized global changes. Verify that a denial has no prohibited side
effects. Do not log secrets.

Use existing authoritative evidence storage: a stable task/operation ID, source and revision, policy/skill identifiers and hashes, timestamps, start/commit acknowledgement, observed effects, verification reference, failure/recovery lineage and final disposition. Record one canonical event with multiple derived views; avoid parallel ledgers. Distinguish requested, started, committed, verified, failed, denied, stalled and unverified; confidence is telemetry, not proof. Reconcile uncertain outcomes before retrying a mutation. Pin skill bundles by deterministic content hash, and record authorized version changes and reasons; confirm actual locking and tamper detection before claiming enforcement.

The operation record follows `REQUESTED → AUTHORIZED → STARTED → COMMITTED
→ VERIFIED` only when each transition has its own evidence. `DENIED`,
`FAILED`, `PARTIAL`, `STALLED`, and `UNVERIFIED` are explicit dispositions,
not success aliases. A tool response can establish that a request started or
returned; only independent observation establishes the effect, and a commit
without outcome verification is not task completion. If a timeout leaves
commit state uncertain, reconcile by operation identity before retrying.

## 6. Independent acceptance and creative freedom
The producer cannot silently change its rubric or self-certify consequential outcomes. An independent verification path should inspect locked requirements, source/artifacts and objective evidence; for consequential creative work use a fresh evaluator context without builder reasoning, and a different model family where practical. Objections must cite concrete evidence. Classify verified, failed or unverified per requirement; subjective taste remains human-owned. A human override can waive an overridable criterion, not an operational prohibition. Record the exception and authority.

Domain-specific checks live in skills, not in universal LBE policy. Engineering: actual runtime effects, regression, recovery, portability. Research: source provenance, contradictory evidence, confidence. Motion: timeline/schema and curve analysis, beat/loop/hold checks, render artifacts and human judgment. Preserve room for intentional mechanical motion, unusual composition or alternative implementation methods where the approved contract permits them.

### Motion pilot reference
The supplied research proposes a five-second logo pilot: one locked skill, paired passing and seeded defective fixtures (easing, linear reveal, truncated hold, typography deformation, flicker/jitter, unapproved assets), structural inspection before targeted renders, independent evaluation, and human sign-off for subjective quality. Promotion requires catching all specified seeded defects and zero unsupported completion claims; also verify valid controls are accepted and intentional authorized exceptions are handled. This is a pilot criterion, not a universal guarantee. Lottie/SVG format and player-specific assumptions, numerical defaults and cited research require validation before encoding; do not treat them as universal physical laws. Keep the creative skill and independent Image Generation Engine separate from BirdEye implementation scope.

## 7. Stage 0A governance architecture acceptance

Stage 0A establishes the governance contract and authority map; it is not an
enforcement test and does not authorize source transfer, execution, or
migration.

| Requirement | Stage 0A deliverable | Current state |
|---|---|---|
| Authority and ownership | BirdEye master role, complete LBE CLI feature/tool set through its clone for all execution, distinct audit-service role, Oracle, PC, Brew, specialist-skill, and human decision owners mapped without adding a parallel authority | PARTIAL; clone parity, dispatch, and BirdEye integration evidence remain unresolved |
| Universal rules | Hard boundaries, mandatory acceptance, overridable craft defaults, delegated choices, and human judgment distinguished | PROPOSED in this document; reconcile to canonical LBE policy |
| Agent lifecycle | Decision continuity, dynamic capability/skill selection, bounded execution, independent observation, recovery, and final evidence defined | PROPOSED |
| Drift and autonomy | Approved work preserved; duplicate attempts, iteration/compute budgets, escalation, and scope changes governed | PROPOSED |
| Skill provenance | Task-pinned bundle identity, authorized changes, and tamper evidence defined | PROPOSED; enforcement evidence absent |
| Evidence and evaluation | Start/commit/verified states, lineage, independent evaluation, and human-owned subjective acceptance defined | PROPOSED; canonical evidence owner/schema unresolved |
| Domain freedom | Universal safety boundaries separated from engineering, research, and creative craft rules | PROPOSED; motion research remains unverified input |

Stage 0A is **PARTIAL** until the BirdEye/clone ownership boundary, complete
clone feature/tool parity, all-execution governance, workspace scope,
memory/knowledge ownership, and applicable execution contracts are
reconciled. Planning can continue from supplied evidence; the operational
restrictions remain in force.

Read-only discovery found application-level capability authorization and
receipts in an LBE source candidate, but no verified OS isolation boundary.
The current machine-gate snapshot is OPEN for the LBE-owned Rust TUI product
slice and sets `implementation_allowed=true`; it does not authorize BirdEye
boundary testing. The checked-out branch differs from local `main`, the
worktree has 299 dirty entries, the gate's active plan and configured intent
ledger are missing, and its active intent/index revision do not reconcile.
The canonical TUI workspace is absent. The PATH `lbe` shim targets a missing
entry point; a separate installed Python entry point was not invoked and its
recorded source path is absent. A targeted review did not find a dedicated
owner-authorized isolation-certification route in the current gate
documents/scripts/tests. These findings do not authorize source execution or
application testing; Stage 0C remains open for those actions. They do not
change the target architecture: preserve BirdEye's existing independent LBE
clone for all execution, with registered workspace identity defining the
scope of workspace-bound operations and intent-triggered indexing.

## 8. Stage 0C enforcement-readiness acceptance

These are later runtime gates, not substitutes for Stage 0A/0B architecture.
They must be tested only after an authorized boundary exists.

| Requirement | Required evidence |
|---|---|
| LBE clone and scope | Complete LBE CLI feature/tool parity through the existing BirdEye clone and distinct agent-facing audit-service contract |
| All-execution dispatch | Existing clone outcomes preserved for every execution, with registered workspace identity defining workspace scope; observed side-effect evidence |
| Test isolation | Enforced filesystem, process/subprocess, network, credential, and environment boundaries |
| Exposure | Actual tool listings and invocation tests for permitted, hidden, denied, unavailable, and indirect routes |
| Skill integrity | Locked bundle hash, authorized change history, and tamper-denial evidence |
| Evidence integrity | Start/commit reconciliation, independent outcome check, recovery, and cross-session lineage |
| Agent behaviour | Tests for preserving approved decisions, drift, duplicate prevention, and bounded failure recovery |
| Domain acceptance | Engineering and creative representative checks; no self-certified completion |

Stage 0C remains **BLOCKED for execution and migration**: clone parity,
all-execution dispatch, enforcement, and Test isolation are unverified. Do not execute
BirdEye source or perform migration until the applicable architecture and
boundary gates pass. Final integration remains owner-controlled.

The 28 November audit recorded in Linear issue
[`LET-139`](https://linear.app/letterblack-gen/issue/LET-139/birdeye-live-audit-reconcile-zero-index-current-roots-and-oracle-tool)
reports one allowed read-only `hostname` execution and a denied `pwd`
request. This is limited evidence about that route; it does not prove
filesystem, process/subprocess, network, or credential isolation. No
boundary-escape test is accepted from that report.

## 9. References and handoff
- Letterblack Capability Ecosystem: existing authority and capability architecture; reconcile full canonical documents before implementation.
- Supplied `BIRDEYE_IMPLEMENTATION.md`, sections 2, 4–7; `AGENTS.md` operating contract; `WORKSPACE_MANIFEST.json` (unverified enforcement, implementation not started).
- `Birdeye_architecture.pdf` (28 November 2026 reconciliation): LET-126/LET-121 job-triggered governance and the distinction between caller-specific capability exposure and the authorized job boundary. Its historical tool listing is evidence, not current runtime proof.
- `BIRDEYE_CONSOLIDATED_CODEX_INSTRUCTIONS.md` and `BirdEye_Pre_Migration_Readiness_Plan.md`: user-controlled, individually registered project roots; distinguish project registration from task registration.
- User-supplied [`Motion Craft, Perceptual Science, and Evidence-First Governance for the BirdEye Pilot`](Motion%20Craft%2C%20Perceptual%20Science%2C%20and%20Evidence-First%20Governance%20for%20the%20BirdEye%20Pilot.md); research claims are unverified input, not universal policy.
- BirdEye knowledge router returned GPT-K references `project-engineering/projects/lbe-product-definition/CROSS_WORKSPACE_CONTRACT.md`, `ai-agents/machine-capability-discovery-and-governed-execution.md`, `project-engineering/letterblack-birdeye-local-evidence-and-governed-execution.md`; full reconciliation remains pending.
- Companion: [02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md](02_BIRDEYE_TOOL_ARCHITECTURE_AND_REDEVELOPMENT.md). Stage 0B consumes this contract; enforcement is active throughout all later stages.
