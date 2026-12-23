"""Deterministic authorization resolver for R6C.

This layer decides whether a requested capability is already within delegated
runtime authority. It does not execute tools, mutate the workspace, or create
new policy.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .mode_controller import ModeDecision


class AuthorizationVerdict(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    ESCALATE = "ESCALATE"


@dataclass(frozen=True)
class AuthorizationRequest:
    mode_decision: ModeDecision
    capability: str
    within_workspace_scope: bool = True
    explicitly_forbidden: bool = False
    destructive: bool = False
    destructive_authorized: bool = False
    persistent_policy_change: bool = False
    persistent_policy_authorized: bool = False
    intent_scope_conflict: bool = False
    approval_granted: bool = False
    operation_id: str | None = None
    workspace_id: str | None = None
    workspace_root: str | None = None
    workspace_permission: str | None = None
    policy_path: str | None = None
    policy_sha256: str | None = None
    policy_mode: str | None = None
    classification: str | None = None
    evaluated_boundaries: tuple[tuple[str, str], ...] = ()
    forbidden_rule: str | None = None
    approval_metadata: tuple[tuple[str, str], ...] = ()
    stale_approval_policy_sha256: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.mode_decision, ModeDecision):
            raise TypeError("mode_decision must be a ModeDecision")
        if not isinstance(self.capability, str) or not self.capability.strip():
            raise ValueError("capability must be a non-empty string")


@dataclass(frozen=True)
class AuthorizationDecision:
    verdict: AuthorizationVerdict
    capability: str
    rationale: str
    recovery: str | None = None
    violated_rule: str | None = None
    evaluated_boundaries: tuple[tuple[str, str], ...] = ()
    policy_path: str | None = None
    policy_sha256: str | None = None
    policy_mode: str | None = None
    classification: str | None = None
    workspace_id: str | None = None
    workspace_root: str | None = None
    workspace_permission: str | None = None
    mode: str | None = None
    mode_rationale: str | None = None
    approval_applied: bool = False
    approval_metadata: tuple[tuple[str, str], ...] = ()

    def to_evidence_dict(self) -> dict[str, Any]:
        """Serialize decision-time authority evidence without post-hoc reconstruction."""
        approval_dict: dict[str, Any] = {"applied": self.approval_applied}
        for key, value in self.approval_metadata:
            approval_dict[key] = value
        return {
            "decision": self.verdict.value,
            "capability": self.capability,
            "why": self.rationale,
            "recovery": self.recovery,
            "violated_rule": self.violated_rule,
            "policy_mode": self.policy_mode,
            "classification": self.classification,
            "policy": {
                "path": self.policy_path,
                "sha256": self.policy_sha256,
                "mode": self.policy_mode,
            },
            "workspace": {
                "id": self.workspace_id,
                "root": self.workspace_root,
                "permission": self.workspace_permission,
            },
            "mode": {
                "name": self.mode,
                "rationale": self.mode_rationale,
            },
            "boundaries": dict(self.evaluated_boundaries),
            "approval": approval_dict,
        }


def _short_sha(sha: str | None) -> str:
    return sha[:12] if isinstance(sha, str) and len(sha) >= 12 else (sha or "unhashed")


def _has_rich_context(request: AuthorizationRequest) -> bool:
    return bool(
        request.evaluated_boundaries
        or request.policy_sha256
        or request.workspace_id
        or request.policy_mode
    )


def _deny_recovery(request: AuthorizationRequest, boundaries: dict[str, str]) -> str:
    if boundaries.get("blocked_commands", "").startswith("violated"):
        return (
            f"Command matched hard boundary ({boundaries['blocked_commands']}). "
            "Use a direct, non-destructive argv without shell-bypass flags."
        )
    if boundaries.get("command_allowlist", "").startswith("violated"):
        return (
            "This workspace explicitly enabled governance.allowed_commands. "
            "Add the command prefix to allowed_commands or set allowed_commands to [] for boundary-only mode."
        )
    if boundaries.get("workspace_boundary", "").startswith("violated"):
        ws_root = request.workspace_root or "<registered root>"
        return (
            f"Target path escapes registered workspace root '{ws_root}'. "
            "Operate inside the registered root or register the target root explicitly."
        )
    if boundaries.get("shell_wrapper", "").startswith("violated"):
        return "Shell wrappers (cmd/bash/sh) are disallowed; invoke the target executable directly via argv."
    if boundaries.get("dangerous_command", "").startswith("violated"):
        return "Destructive commands are forbidden by hard policy; use a non-destructive alternative."
    if boundaries.get("explicit_policy_block", "").startswith("violated"):
        return f"Satisfy the cited boundary ({request.forbidden_rule or 'active policy'}) before retrying."
    return "Adjust the operation or workspace scope to satisfy the cited boundary rule."


def _build_decision(
    request: AuthorizationRequest,
    *,
    verdict: AuthorizationVerdict,
    capability: str,
    rationale: str,
    recovery: str | None = None,
    violated_rule: str | None = None,
    approval_applied: bool = False,
) -> AuthorizationDecision:
    return AuthorizationDecision(
        verdict=verdict,
        capability=capability,
        rationale=rationale,
        recovery=recovery,
        violated_rule=violated_rule,
        evaluated_boundaries=request.evaluated_boundaries,
        policy_path=request.policy_path,
        policy_sha256=request.policy_sha256,
        policy_mode=request.policy_mode,
        classification=request.classification,
        workspace_id=request.workspace_id,
        workspace_root=request.workspace_root,
        workspace_permission=request.workspace_permission,
        mode=request.mode_decision.mode,
        mode_rationale=request.mode_decision.rationale,
        approval_applied=approval_applied,
        approval_metadata=request.approval_metadata if approval_applied else (),
    )


def resolve_authorization(request: AuthorizationRequest) -> AuthorizationDecision:
    """Resolve existing delegated authority as ALLOW, DENY, or ESCALATE.

    ALLOW means the active typed mode already delegates the capability for the
    requested scope. DENY is reserved for an explicitly forbidden operation.
    ESCALATE means the operation would expand or conflict with current authority.
    Structured rationales and recovery guidance are generated at decision time
    from the evaluated policy, mode, and boundary facts.
    """
    if not isinstance(request, AuthorizationRequest):
        raise TypeError("request must be an AuthorizationRequest")

    capability = request.capability.strip()
    rich = _has_rich_context(request)
    boundaries = dict(request.evaluated_boundaries)
    ws_label = request.workspace_id or "workspace"
    perm_label = request.workspace_permission or "unspecified"
    policy_mode = request.policy_mode or "boundary-only"
    cls_label = request.classification or capability
    sha_tag = _short_sha(request.policy_sha256)
    op_hint = f"operation_id={request.operation_id}" if request.operation_id else "this operation"

    if request.explicitly_forbidden:
        violated = [
            f"{name}: {state}"
            for name, state in request.evaluated_boundaries
            if state.startswith("violated")
        ]
        rule = request.forbidden_rule or "explicitly-forbidden-policy"
        if rich:
            detail = "; ".join(violated) if violated else rule
            rationale = (
                f"Denied by active policy in workspace '{ws_label}' "
                f"(permission={perm_label}, mode={request.mode_decision.mode}, "
                f"policy={policy_mode}, policy_sha256={sha_tag}): {detail}."
            )
            recovery = _deny_recovery(request, boundaries)
        else:
            rationale = (
                f"Denied by active policy ({rule}; capability={capability}, "
                f"mode={request.mode_decision.mode})."
            )
            recovery = _deny_recovery(request, boundaries)
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.DENY,
            capability=capability,
            rationale=rationale,
            recovery=recovery,
            violated_rule=rule,
        )

    if request.approval_granted:
        if not request.within_workspace_scope:
            return _build_decision(
                request,
                verdict=AuthorizationVerdict.ESCALATE,
                capability=capability,
                rationale=(
                    "Approval cannot expand beyond the active workspace scope."
                    if not rich
                    else (
                        f"Escalated in workspace '{ws_label}' (policy_sha256={sha_tag}): "
                        "explicit approval cannot expand beyond the active workspace scope."
                    )
                ),
                recovery=(
                    f"Target a path inside registered root '{request.workspace_root or ws_label}' "
                    "or register the target root explicitly."
                    if rich
                    else None
                ),
                violated_rule="workspace-scope-boundary",
            )
        if request.intent_scope_conflict:
            return _build_decision(
                request,
                verdict=AuthorizationVerdict.ESCALATE,
                capability=capability,
                rationale=(
                    "Approval cannot resolve an unresolved intent or scope conflict."
                    if not rich
                    else (
                        f"Escalated in workspace '{ws_label}' (policy_sha256={sha_tag}): "
                        f"explicit approval cannot resolve intent/scope conflict for capability '{capability}'."
                    )
                ),
                recovery=(
                    "Align the requested capability with the command's actual effect (read-only vs mutating) before retrying."
                    if rich
                    else None
                ),
                violated_rule="intent-scope-conflict",
            )
        if rich:
            meta = dict(request.approval_metadata)
            approver = meta.get("approved_by") or "owner"
            cleared = [
                name
                for name, state in request.evaluated_boundaries
                if state.startswith("cleared") or state.startswith("inactive")
            ]
            cleared_note = f" Cleared {', '.join(cleared)}." if cleared else ""
            rationale = (
                f"Allowed via explicit approval by '{approver}' for {op_hint} in workspace '{ws_label}' "
                f"(permission={perm_label}, mode={request.mode_decision.mode}, "
                f"policy={policy_mode}, policy_sha256={sha_tag}).{cleared_note}"
            )
        else:
            rationale = "Explicit Agent Wall approval authorizes this operation."
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.ALLOW,
            capability=capability,
            rationale=rationale,
            approval_applied=True,
        )

    stale_note = (
        f" Prior approval under stale policy_sha256={_short_sha(request.stale_approval_policy_sha256)} "
        f"was rejected because current policy_sha256={sha_tag}."
        if request.stale_approval_policy_sha256
        else ""
    )

    if capability not in request.mode_decision.capabilities:
        if rich:
            rationale = (
                f"Escalated ({cls_label} in {perm_label} workspace '{ws_label}', "
                f"mode={request.mode_decision.mode}, policy={policy_mode}, policy_sha256={sha_tag}): "
                f"capability '{capability}' is not enabled by {request.mode_decision.mode} mode "
                f"({request.mode_decision.rationale}).{stale_note}"
            )
            recovery = (
                f"Run a read-only command, switch to a write_allowed workspace, or record owner approval "
                f"for {op_hint} under current policy_sha256={sha_tag}."
            )
        else:
            rationale = (
                f"Capability '{capability}' is not enabled by "
                f"{request.mode_decision.mode} mode policy."
            )
            recovery = None
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.ESCALATE,
            capability=capability,
            rationale=rationale,
            recovery=recovery,
            violated_rule="lbe-capability-escalation",
        )

    if not request.within_workspace_scope:
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.ESCALATE,
            capability=capability,
            rationale=(
                "Operation expands beyond the active workspace scope."
                if not rich
                else (
                    f"Escalated in workspace '{ws_label}' (policy_sha256={sha_tag}): "
                    "operation expands beyond the active workspace scope."
                )
            ),
            recovery=(
                f"Operate inside registered workspace root '{request.workspace_root or ws_label}'."
                if rich
                else None
            ),
            violated_rule="workspace-scope-boundary",
        )

    if request.intent_scope_conflict:
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.ESCALATE,
            capability=capability,
            rationale=(
                "Operation has unresolved intent or scope conflict."
                if not rich
                else (
                    f"Escalated in workspace '{ws_label}' (mode={request.mode_decision.mode}, "
                    f"policy_sha256={sha_tag}): caller requested read-only/inspect capability for a "
                    f"{cls_label} operation requiring '{capability}'."
                )
            ),
            recovery=(
                "Invoke a read-only command for inspect capability, or omit the read-only capability override "
                "on an authorized write_allowed workspace."
                if rich
                else None
            ),
            violated_rule="intent-scope-conflict",
        )

    if request.destructive and not request.destructive_authorized:
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.ESCALATE,
            capability=capability,
            rationale=(
                "Destructive operation exceeds delegated authority."
                if not rich
                else (
                    f"Escalated in workspace '{ws_label}' (policy_sha256={sha_tag}): "
                    "destructive operation exceeds delegated authority."
                )
            ),
            recovery=(
                f"Use a non-destructive alternative or obtain explicit destructive authorization for {op_hint}."
                if rich
                else None
            ),
            violated_rule="destructive-authority-escalation",
        )

    if request.persistent_policy_change and not request.persistent_policy_authorized:
        return _build_decision(
            request,
            verdict=AuthorizationVerdict.ESCALATE,
            capability=capability,
            rationale=(
                "Persistent policy change is not already delegated."
                if not rich
                else (
                    f"Escalated in workspace '{ws_label}' (policy_sha256={sha_tag}): "
                    "persistent policy change requires explicit owner authorization."
                )
            ),
            recovery=(
                f"Submit a dedicated governance-only policy change with owner approval for {op_hint}."
                if rich
                else None
            ),
            violated_rule="persistent-policy-escalation",
        )

    if rich:
        cleared = [
            name
            for name, state in request.evaluated_boundaries
            if state.startswith("cleared") or state.startswith("inactive")
        ]
        cleared_note = f" Cleared {', '.join(cleared)}." if cleared else ""
        rationale = (
            f"Allowed ({cls_label} in {perm_label} workspace '{ws_label}', "
            f"mode={request.mode_decision.mode} [{request.mode_decision.rationale}], "
            f"policy={policy_mode}, policy_sha256={sha_tag}): no hard boundary violated.{cleared_note}"
        )
    else:
        rationale = "Capability is already authorized by the active runtime policy."
    return _build_decision(
        request,
        verdict=AuthorizationVerdict.ALLOW,
        capability=capability,
        rationale=rationale,
    )
