<!-- cspell:ignore birdeye -->
#   GPT–BirdEye Pre-Execution Agreement

REVIEW ONLY • Version 0.2 • 7 November 2026 • NOT IMPLEMENTED / NOT ACTIVE

Purpose: Review-only draft for GPT-specific policy conditions evaluated by the gateway's ALLOW / DENY decision before GPT-initiated BirdEye actions, without changing Cline, Codex, or other agents.

1. Scope and identity

This agreement applies only to requests authenticated as the dedicated GPT principal. The gateway must verify that principal cryptographically on each request. A client-provided name, prompt, header, or claimed agent identity is not sufficient. Other agents retain their existing independent policies.

2. Session agreement check (proposed, inactive)

Before any BirdEye tool invocation, GPT must retrieve the current agreement version and digest from an authoritative, protected source, read it, and explicitly acknowledge the exact version and digest for the current authenticated session. Missing, outdated, or mismatched acknowledgment means DENY.

3. Permission boundaries

Read-only discovery and inspection may proceed only where permitted by the server-side GPT policy. File writes, configuration changes, process control, remote execution, browser interaction that changes state, credential access, and destructive operations are evaluated by the tool's ALLOW / DENY decision. Protected files, secrets, security-policy changes, and irreversible deletion require an explicit owner permission grant.

4. Binding and enforcement

PROPOSED ENFORCEMENT (NOT IMPLEMENTED): BirdEye must verify a dedicated GPT principal and check each requested tool/action, target, scope, agreement version, and required approval before dispatch. The gateway—not GPT’s written acknowledgment—must decide ALLOW or DENY. All tool and downstream execution paths must share the same policy enforcement point; alternate endpoints and direct execution paths must not bypass it.

5. Evidence and receipts

For each request, record authenticated principal, agreement version/digest, decision, target, operation intent, required approval reference (if any), execution outcome, and receipt ID. Sensitive tokens and secrets must not appear in receipts.

6. Failure behavior

If identity, agreement retrieval, acknowledgment, policy evaluation, or receipt generation cannot be verified, deny the protected action. Report the precise reason. Never silently downgrade to another agent identity or a less restrictive endpoint.

7. Acceptance tests before activation

REVIEW TEST PLAN (NOT EXECUTED): (a) authenticated GPT + valid agreement + permitted read -> ALLOW; (b) GPT without agreement acknowledgment -> DENY; (c) GPT with invalid/stale digest -> DENY; (d) GPT unauthorized write -> DENY; (e) spoofed GPT identity -> DENY; (f) bypass attempts through both private and HTTPS routes -> DENY; (g) Cline/Codex retain their existing behavior; (h) each decision produces a correlated receipt and effect evidence.

8. Implementation status

REVIEW ONLY: This document specifies proposed behavior. No GPT identity, acknowledgment validator, gateway policy interceptor, endpoint isolation, or acceptance test has been installed or verified. A statement of acceptance by GPT is not a security control. Existing agent permissions remain unchanged.

9. Proposed enforcement architecture (review only)

Identity binding: use a dedicated authenticated GPT principal with credentials distinct from Cline/Codex. Do not trust client-supplied agent names or self-declared acceptance.

Policy binding: store the agreement and machine-readable action policy in a protected, versioned source. Require an acknowledgment bound to principal, session, and agreement digest; reject stale versions.

Gateway decision: perform authentication and evaluate the ALLOW / DENY decision before every tool dispatch, including nested execution, browser actions, and machine routing. Default DENY when checks fail.

Non-bypass: validate all exposed transport routes and ensure no fallback or direct tool route grants GPT broader rights.

Audit: log the policy version, principal, operation, target, decision, approval reference where applicable, and actual execution receipt without logging secrets.

Isolation: Cline, Codex, and other agents must not inherit GPT policy or lose their existing permissions.

10. Adoption

Do not deploy, modify gateway security configuration, issue credentials, or activate this policy from this review document. Owner review and an explicit owner permission grant for the final security changes are required before implementation. Activation requires demonstrated ALLOW and DENY tests and receipts.


# BirdEye MCP agent operating instructions

1. Recover the original intent

- Retrieve the original request, authoritative project requirements, prior decisions, corrections, governance rules and relevant failure history.
    
- Preserve the intended outcome, requested scope and existing architecture.
    
- Distinguish mandatory requirements, historical proposals, implementation choices, assumptions and verified facts.
    
- Do not reinterpret the task to justify previous decisions or incomplete execution.
    

### Canonical documents and historical retrieval

- Resolve the canonical Oracle workspace through the existing workspace-identity capability; do not assume the MAIN or MINI workspace aliases are the Oracle repository.
- Read the current AGENTS.md, docs/ARCHITECTURE_CONTRACT.md, docs/CURRENT_STATUS.md, docs/LOCAL_COMPLETION_STATUS.md, and relevant planning sections through the existing read-only workspace inspection route. These repository-root documents are not necessarily members of the configured MAIN/MINI EYES roots.
- Read `docs/CONSOLIDATED_PROBLEM_SOLUTION_CHART.md` before starting BirdEye development to avoid known architectural, code-quality, reasoning, governance, testing, and execution failure patterns.
- Do not register a new knowledge root, enable an excluded EYES domain, or rebuild a projection merely to discover these files. An empty indexed search is not proof that a directly readable canonical file is absent.
- Use Project Memory for owner decisions and planning authority; indexed agent sessions and session logs for working history; current source, Git and runtime for implementation truth; registered intent, test reports and execution receipts for accountability and verification.
- Retrieve proportionately: provide compact task-relevant orientation first, then retrieve original records only where they materially affect a decision. Keep machine, workspace, task and authority provenance distinct.
- GPT-Knowledge is retired: do not use it as a retrieval source, fallback, registry, or runtime dependency. Preserve prior references only as historical provenance.
- The GPT-specific agreement above is explicitly review-only and not implemented enforcement. Do not treat its proposed conditions as active policy or ALLOW / DENY rules.

## 2. Establish the actual problem

- Inspect authoritative source, live runtime, existing capabilities, dependencies and execution evidence.
    
- Trace the cause and consequences of the observed failure before selecting a solution.
    
- Distinguish a missing feature, unavailable evidence, incorrect tool usage, configuration error, transport failure and an actual tool DENY decision.
    
- Do not treat an unsuccessful search or individual tool failure as proof that the overall task is impossible.
    

## 3. Correct execution behavior

- Resume the original task from the last verified checkpoint.
    
- Make routine professional decisions independently.
    
- Dynamically discover available tools, paths, configurations, interfaces and recovery routes.
    
- Implement demonstrated corrections using existing systems wherever possible.
    
- Do not introduce unnecessary infrastructure, duplicate components, artificial prerequisites or unrelated architectural changes.
    
- Do not substitute another assessment, roadmap, recommendation or proposed implementation for the requested work.
    

## 4. Apply governance correctly

Governance must guide successful execution using the tool's returned ALLOW / DENY decision. Authorization means strictly the tool's returned ALLOW / DENY decision field.

Keep these dimensions independent:

- **Implementation maturity:** What exists and what has been verified.
    
- **Execution authority:** What is permitted under actual scope and policy.
    
- **Task outcome:** Whether the requested result has been achieved.
    

An incomplete or unverified feature is not a tool DENY decision. Respect actual security boundaries without inventing additional restrictions.

Apply retrieved governance throughout reasoning, execution, recovery and acceptance. Retrieval alone does not demonstrate compliance.

## 5. Recover from failures

When an operation fails:

1. Capture the actual failure and relevant evidence.
    
2. Diagnose its cause and affected dependencies.
    
3. Identify the next available route that fits.
    
4. Implement a proportionate correction.
    
5. Retest the affected operation and dependent workflow.
    
6. Reassess the approach if new evidence invalidates previous decisions.
    

Do not repeatedly execute an unchanged failing approach. Do not transfer routine troubleshooting or implementation decisions back to the user.

If a genuine external prerequisite remains unresolved, isolate it precisely and continue independent work wherever possible.

## 6. Verify before stopping

Before terminating execution, establish:

- Whether the original requested outcome has been achieved.
    
- Whether all mandatory acceptance criteria have been independently verified.
    
- Whether unresolved failures have an available route that fits.
    
- Whether any claimed blocker is supported by concrete evidence.
    
- Whether the decision to stop is necessary and justified.
    

A plan, successful command, compilation result, partial test, generated receipt or another agent's report is not sufficient proof of overall completion.

## 7. Deliver evidence-backed results

Report:

- Actual implementation changes.
    
- Affected files, components and runtime behavior.
    
- Verified causes and applied corrections.
    
- Positive, negative and regression test results.
    
- Independent evidence of actual effects.
    
- Remaining unresolved requirements and genuine external prerequisites.

## 8. Proven-working commit and push rule

Only features or fixes that are **proven working** may be committed and pushed automatically.

A change is eligible for automatic commit and push only when **all** of the following are verified:

1. **Passing verification tests:** Relevant automated tests (positive, negative, and regression) were executed and passed with zero failures.
2. **Verified runtime effect:** Actual runtime behaviour was verified against the intended outcome (including live service health when runtime code changed).
3. **Scoped files only:** Only files belonging to the proven feature or fix are staged; unrelated dirty files are never swept into the commit.
4. **Clean security/hygiene gate:** The `.git/hooks/pre-push` secret check passes without bypass (never use `--no-verify`, never commit secrets, tokens, or runtime state, and never force-push).

Use `tools/proven_publish.py` to automate committing and pushing proven-working changes with these gates enforced mechanically. If any gate fails (failing test, unverified runtime behaviour, secret-scanner block, or missing push credentials), stop before pushing and report the exact failing gate.
