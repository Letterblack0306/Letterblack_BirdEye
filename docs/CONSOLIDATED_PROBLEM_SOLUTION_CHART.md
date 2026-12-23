# Consolidated problem–solution chart

> **Reference guide:** Consult this document alongside `AGENTS.md` when relevant to BirdEye development to avoid recurring failure patterns.

The 140 previously identified entries are grouped below by underlying engineering problem rather than treated as 140 independent defects. Each solution includes an acceptance condition to prevent superficial fixes.

## 1. Architecture and implementation

| Problem | Required solution | Acceptance condition |
| --- | --- | --- |
| Architecture fragmentation | Consolidate around existing canonical implementations. | No unjustified duplicate components. |
| Unnecessary infrastructure | Establish necessity through evidence before introducing infrastructure. | Existing alternatives evaluated. |
| Hardcoded paths and endpoints | Use configuration and dynamic discovery. | Works across supported environments. |
| Duplicate MCPs and mounts | Identify dependencies and remove confirmed redundancy. | Existing functionality remains intact. |
| Interface incompatibility | Reconcile caller and runtime contracts. | Actual integration passes. |
| Unnecessary dependencies | Reuse existing capabilities and minimize coupling. | Standalone functionality preserved. |
| Configuration drift | Reconcile source, installed configuration and runtime state. | All three agree. |
| Missing runtime modules | Validate installation and dependency packaging. | Clean installation works. |

## 2. Code quality and system hygiene

| Problem | Required solution | Acceptance condition |
| --- | --- | --- |
| Poor error handling | Implement accurate error propagation and actionable diagnostics. | Failures produce correct results and exit codes. |
| Timing-dependent failures | Use readiness detection and bounded waits where appropriate. | Reliable execution across repeated tests. |
| Orphaned processes | Implement process lifecycle management. | No unintended residual processes. |
| Temporary artifact accumulation | Manage temporary resources and cleanup. | No unexplained test residue. |
| Repeated terminal flickering | Trace subprocess creation and correct the responsible implementation. | No unintended console windows during normal operation. |
| Nonpersistent configurations | Verify persistence mechanisms. | Configuration survives restart. |
| Unexplained legacy files | Establish ownership, purpose and dependencies before removal. | No unnecessary files or broken dependencies. |
| Inconsistent code behavior | Reconcile implementation paths and shared contracts. | Equivalent operations behave consistently. |
| Unmeasured resource overhead | Profile CPU, memory, disk and execution costs. | Performance decisions supported by measurements. |

## 3. Agent reasoning and decision-making

| Problem | Required solution | Acceptance condition |
| --- | --- | --- |
| Unsupported assumptions | Discover and verify relevant facts before deciding. | Material decisions supported by evidence. |
| False prerequisites | Test existing capabilities before requesting additional setup. | No unnecessary user intervention. |
| Ignored historical decisions | Retrieve relevant decisions and corrections. | Known failures are not repeated without justification. |
| Incorrect capability claims | Inspect actual runtime capabilities. | Capability claims match tested behavior. |
| Empty results treated as failures | Distinguish no-match results from operational errors. | Accurate diagnosis. |
| Premature architectural decisions | Establish causes, dependencies and consequences first. | Solution addresses demonstrated root cause. |
| Repeating failed approaches | Reassess the approach when evidence contradicts it. | Meaningful corrective action. |
| Unrequested scope expansion | Preserve the original user objective and constraints. | No unrelated modifications. |
| Excessive user dependency | Resolve recoverable issues within existing authorization. | User intervention only when genuinely necessary. |

## 4. Governance and authorization

| Problem | Required solution | Acceptance condition |
| --- | --- | --- |
| Governance exists only in documentation | Connect relevant requirements to operational behavior. | Enforcement demonstrated through tests. |
| Governance bypass | Inspect all applicable execution routes. | No unintended bypass of required controls. |
| Unnecessary restrictions | Reconcile restrictions with actual user authorization. | Authorized operations remain functional. |
| Authorization confused with correctness | Evaluate permission and technical correctness separately. | Both independently established. |
| Missing execution receipts | Bind execution evidence to the relevant obligation. | Receipts accurately represent performed work. |
| Incorrect obligation closure | Require evidence satisfying the original obligation. | Unrelated successes cannot close obligations. |
| Unused governance fields | Identify consumers and actual effects. | Each retained field has a justified purpose. |
| Inconsistent policy enforcement | Reconcile policy behavior across applicable routes. | Equivalent authorization decisions. |
| Governance obstructing recovery | Support authorized corrective execution. | Recoverable failures can progress without bypassing controls. |

## 5. Testing and acceptance

| Problem | Required solution | Acceptance condition |
| --- | --- | --- |
| Premature completion | Evaluate the original user objective. | Actual requested outcome demonstrated. |
| Unit tests substituted for runtime tests | Test installed and deployed functionality. | Real user journey succeeds. |
| Agent reports accepted as evidence | Independently inspect underlying results. | Claims supported by direct evidence. |
| Failure paths ignored | Test relevant negative and recovery scenarios. | Predictable failure and recovery behavior. |
| Fixes not retested | Retest affected functionality after correction. | Original defect no longer reproducible. |
| Failed checks ignored | Propagate failures into acceptance decisions. | Failed mandatory checks prevent false acceptance. |
| Cross-machine assumptions | Independently verify each affected environment. | Machine-specific evidence available. |
| Restart behavior ignored | Test clean startup and persistence. | Functionality survives restart. |
| External failures misclassified | Distinguish external prerequisites from local defects. | Accurate failure attribution. |
| Documentation substituted for fixes | Verify actual implementation changes. | Operational defect resolved. |

## 6. Professional execution and accountability

| Problem | Required solution | Acceptance condition |
| --- | --- | --- |
| Reporting instead of resolving | Investigate and correct recoverable failures when authorized. | Actual corrective execution. |
| Unsupported completion claims | Report only demonstrated outcomes. | No misleading success statements. |
| Repeated user supervision | Retain relevant constraints and continue authorized work. | Reduced unnecessary intervention. |
| Concealed or omitted failures | Disclose material failures and unresolved risks. | Accurate overall project status. |
| Unnecessary work | Evaluate relevance and necessity before execution. | Work contributes to the requested objective. |
| Unexplained modifications | Maintain traceability of consequential changes. | Purpose and effects are identifiable. |
| Inconsistent project records | Reconcile evidence across project systems. | Status conflicts resolved or explicitly identified. |
| Excessive governance bureaucracy | Apply proportionate controls appropriate to the task. | Governance supports rather than obstructs work. |

## 7. Distribution of previously identified concerns

140 registered concerns:

- Incorrect assumptions: 50 · 35.7%
- Code quality: 40 · 28.6%
- Engineering rules: 20 · 14.3%
- Code hygiene: 15 · 10.7%
- Testing and acceptance: 15 · 10.7%

Counts represent register entries, not independently confirmed incidents or measured severity.

## 8. Corrective operating model

1. **Understand user intent** — Requirements, constraints and authorization
2. **Retrieve evidence** — Source, history and runtime state
3. **Establish root cause** — Dependencies, failure and consequences
4. **Select proportionate solution** — Reuse before introducing changes
5. **Execute authorized correction** — Preserve scope and architecture
6. **Independently verify** — Actual behavior and user outcome
   - **Acceptance passes:** Record verified completion.
   - **Acceptance fails:** Return to diagnosis and correction, or establish a genuine external prerequisite.

**Governing principle:** Prevent known invalid decision patterns without imposing rigid workflows that create new restrictions, unnecessary infrastructure or additional failure points.

---

*Note: This chart consolidates the existing register into proposed corrective measures; it does not claim that these solutions have been implemented or that all historical incidents have been independently verified.*
