# BirdEye MCP agent operating instructions

1. Recover the original intent

- Retrieve the original request, authoritative project requirements, prior decisions, corrections, governance rules and relevant failure history.
    
- Preserve the intended outcome, requested scope and existing architecture.
    
- Distinguish mandatory requirements, historical proposals, implementation choices, assumptions and verified facts.
    
- Do not reinterpret the task to justify previous decisions or incomplete execution.
    

### Canonical documents and historical retrieval

- Resolve the canonical Oracle workspace through the existing workspace-identity capability; do not assume the MAIN or MINI workspace aliases are the Oracle repository.
- Read the current AGENTS.md, docs/ARCHITECTURE_CONTRACT.md, docs/CURRENT_STATUS.md, docs/LOCAL_COMPLETION_STATUS.md, and relevant planning sections through the existing read-only workspace inspection route. These repository-root documents are not necessarily members of the configured MAIN/MINI EYES roots.
- Consult `docs/CONSOLIDATED_PROBLEM_SOLUTION_CHART.md` when relevant to BirdEye development as a reference for known architectural, code-quality, reasoning, governance, testing, and execution failure patterns.
- Do not register a new knowledge root, enable an excluded EYES domain, or rebuild a projection merely to discover these files. An empty indexed search is not proof that a directly readable canonical file is absent.
- Use Project Memory for owner decisions and planning authority; indexed agent sessions and session logs for working history; current source, Git and runtime for implementation truth; registered intent, test reports and execution receipts for accountability and verification.
- Retrieve proportionately: provide compact task-relevant orientation first, then retrieve original records only where they materially affect a decision. Keep machine, workspace, task and authority provenance distinct.
- GPT-Knowledge is retired: do not use it as a retrieval source, fallback, registry, or runtime dependency. Preserve prior references only as historical provenance.

## 2. Establish the actual problem

- Prefer the Command Runner (`workspace_run`) as the primary tool for reading files, finding and searching code, running tests, implementing changes, and verifying pass/fail outcomes directly against the live workspace; its `execution_id` and `receipt_sha256` provide verifiable supporting proof for receipts and completion claims.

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
    
- Whether required user outcomes and applicable acceptance criteria have been independently verified (distinguishing required outcomes from advisory checks).
    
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
4. **Clean security/hygiene gate:** The `.git/hooks/pre-push` secret check and `python tools/birdeye_gate.py --staged` privacy/portability gate pass without bypass (never use `--no-verify`, never commit secrets, tokens, `*.config` user profiles, live host configs, or runtime state, and never force-push).

Use `tools/proven_publish.py` to automate committing and pushing proven-working changes with these gates enforced mechanically. If any gate fails (failing test, unverified runtime behaviour, secret-scanner block, or missing push credentials), stop before pushing and report the exact failing gate.

## 9. Workspace governance & user-configuration isolation

- Preserve concurrent work and existing permissions; reuse established owners (`verify.py`, `tools/birdeye_gate.py`, `source/control/user_profiles.py`) instead of creating duplicate infrastructure.
- Keep named user configuration profiles (`<user_name>.config`) strictly outside the Git repository under `<install_root>/config/users/`; never commit user data, secrets, or live host configuration.
- Installation security policies (`paused`, `system_access=false`, `read_only`, explicit `DENY`) always override user configuration preferences.
- Investigate discrepancies before relocation or manifest refresh, preserve state during deployment, and enforce rules through executable gates (`tools/birdeye_gate.py`, `verify.py`) and CI rather than prose alone.

## 10. Network, connectivity & machine topology contract

- Keep three authorities strictly distinct: **Configuration** (`config/config.json` + `config/managed_child_ports.json`, never committed with live host data), **Manifest** (`verify.py` / `INSTALLATION_MANIFEST.json`), and **Runtime evidence** (observed reachability, actual hostname identity, permissions, latency, and failures).
- Never treat configured topology as verified connectivity; resolve actual execution targets before evaluating permissions, preserve machine ownership and explicit denials, and never introduce a parallel network registry or monitoring database.
