# Governance and Rule Discovery — Agent Routing

**Purpose:** Let agents discover the correct current rule, its enforcing owner, applicable scope, required evidence and legitimate resolution path. This is a navigation document, **not a new gate, replacement policy, or permanent prohibition**. Read [Repository Guide](REPOSITORY_GUIDE.md) for BirdEye ownership and change discipline.

## Where rules actually live

| Source | Start with | What it establishes | What it does not establish |
| --- | --- | --- | --- |
| Active local workspace | `AGENTS.md`, nested instructions, active task/issue definitions, installed hooks/configuration and relevant source | Rules applicable to **this** operation and revision | Applicability to other workspaces |
| BirdEye | [Repository Guide](REPOSITORY_GUIDE.md), `governance.json`, `config.json`, current source, `workspace_identity`, `revision_status`, `workspace_run` receipts | Configured roots, execution observations and actual effect | A reasoner's intent or permission solely from tool availability |
| User-selected external reference | The exact repository or document selected for an explicitly cross-project task | Context for that requested task only | BirdEye runtime authority, required dependency, or permission to change another project |

External references are optional. BirdEye's local configuration, source code, and active local policy remain its own; no external repository is required to start or operate the BirdEye runtime.

## Independent products and optional inspection

BirdEye, original LBE, and Brew are independent products. BirdEye owns its
reused LBE-derived inspection and governance capabilities as native packaged
functionality; it does not depend on a separately deployed LBE or Brew service.
The agent may invoke BirdEye's `lbe` inspection operations when they help
establish facts, retrieve applicable rules, or evaluate evidence. Tool choice
remains with the agent: an LBE inspection call or preflight is not required
before every action, does not authorize an operation, and does not prove task
success.

For execution, resolve the selected BirdEye workspace and apply its actual
configured policy, permission, and protected-operation boundaries. Workspace
registration defines scope; it is not blanket authorization and does not itself
create a manual approval or task-ledger prerequisite. Use task records and
receipts for accountability and explicit acceptance contracts where applicable,
not as universal blockers.

## Fast agent discovery procedure

1. **Understand and resolve proportionately:** determine the user's objective and the target details relevant to it. Discover available BirdEye capabilities and choose the useful ones, including optional `lbe` inspection. Do not perform exhaustive discovery for an ordinary task without a reason. Search results can be stale; a failed search or locked index does not prove a document is absent.
2. **Find the *applicable* rule:** inspect the nearest active `AGENTS.md`/task/issue authority and the installed execution policy for the selected workspace. Do not combine different worktrees, permissions, commits, or documents into a fictitious single policy.
3. **Classify the condition:**
   - **Security/authorization:** identity, credentials, DENY, protected operation or target — enforce until legitimately authorized.
   - **Scope/task:** permitted files, issue registration, task mode — satisfy via the project's approved change path.
   - **Development validation:** lint, test, import, registry, code or evidence check — repair within authorized scope, then re-run.
   - **Release gate:** version, signing, HEAD-bound proof, artifacts, deployment or publishing — enforce at its designated stage.
   - **Advisory/documentation:** historical notes, plans, best practices and information gaps — guide decisions, but do not invent execution DENY.
4. **Find the remediation:** identify the exact denying command/check, owner, source, required evidence, approved repair command/process, and who can authorize any needed scope change. Consult the relevant source directly; do not invent a universal 'fix all blockers' command.
5. **Continue and verify:** fulfil actual prerequisites already authorized, resume the user's objective, observe the real execution effect and use the available evidence/receipt. Do not create a preflight or manual-registration prerequisite where the active contract does not require one; do not request repeated permission where scope already allows the next step.
6. **Escalate only the boundary:** when further progress needs new approval, credentials or a prohibited scope, preserve ongoing work and report that exact condition. Do **not** override DENY, edit guards to force PASS, forge proof or self-approve expanded rights. An unresolved blocked operation is not necessarily a permanently abandoned objective.

## Truth labels and receipts

Report `PROVEN`, `IMPLEMENTED`, `DOCUMENTED`, `INFERRED`, `UNVERIFIED`, `STALE`, or a *specific* `BLOCKED` condition. Where diagnosing a failed attempt, distinguish tool/transport failure, index failure, stale data, configuration, policy denial and observed target behavior.

Required claim chain when applicable: **request → trusted identity → authorization → execution → actual effect → correlated receipt**. A passing test, DENY-path result, registered tool or new document cannot by itself prove an ALLOW-path behavior works.

## BirdEye-specific maintenance notes

- When changing BirdEye itself, consult the [Repository Guide](REPOSITORY_GUIDE.md) and check **live** `governance.json` where applicable; do not assume GitHub write permissions override machine-side policy.
- Preserve all unrelated local changes. Prefer canonical remote documentation edits and reconcile them safely with a dirty checkout rather than replacing modified source or blindly pulling.
- This index does not assert all rules are simultaneously enforced. Enumerate actual active rules from the resolved policy and invoking path when a total or comprehensive audit is required.


## Task continuity and publication scope — 2026-12-18

Recover the original user objective, applicable authority, prior decisions, corrections,
verified progress and unresolved requirements before consequential decisions. Prefer
bounded existing context and evidence retrieval. Do not treat a report, test run or
successful dispatch as the requested implementation. Investigate the cause and effect
of a failure, continue independent authorized work, and retest the actual outcome.
Before stopping, establish completion or the exact unrecoverable boundary and preserve
the remaining objective. An execution-tracking record is not task acceptance.

Publication decisions are distinct from execution and acceptance. To evaluate one
existing completed task, pass its ID in `publication_gate`'s existing `evidence.task_id`
field. The result reports task scope and persisted acceptance status; NOT_APPLICABLE
means an execution-tracking closure, not acceptance of a user deliverable. A missing
or in-progress task is not ready. Calls without a task ID retain workspace/global
readiness semantics; they must not be used as proof of individual task acceptance.
Do not waive actual release policy, owner approval or security boundaries.

Task-specific summary, full status, continuation and publication use the same current-evidence decision. A blank/unknown explicit task ID is blocked, not global scope. Existing publication rows are migrated additively; unknown legacy scope remains unknown. Task-scoped receipts identify the task, acceptance scope and correlated completion/execution. A record update may append requirements but cannot delete existing ones or substitute a new rubric without an approved contract amendment. Completed tracking records never claim user-outcome acceptance. A previously accepted task may become unverified if evidence changes.
