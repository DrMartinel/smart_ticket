#!/usr/bin/env python3
"""
Generate `lib/types/generated.ts` in each frontend (`services/admin-console`,
`services/chat`) from core-api's Pydantic schemas. Both get the same file.

Usage:
    uv run --package core-api python services/core-api/scripts/gen_typescript.py

This is the only legitimate way `generated.ts` changes. Neither frontend
should hand-edit that file — see spec §2 rule 1.
"""

from __future__ import annotations

import os
import sys
from typing import Any
from pathlib import Path

from pydantic import BaseModel

FRONTENDS = ["admin-console", "chat"]

MODELS = [
    "TicketIn",
    "TicketMasked",
    "PriorTurn",
    "NoRunbookProposal",
    "RunbookProposal",
    "InsufficientContext",
    "RetrievalSignals",
    "PolicySignals",
    "TagScoreOut",
    "ClassificationSignals",
    "EngineSignals",
    "TrustSignals",
    "RoutingDecision",
    "CategoryOption",
    "RunbookOption",
    "AIRunRequest",
    "AIRunResponse",
    "ChatTurnOut",
    "AgentPageContextIn",
    "AgentTurnIn",
    "AgentReceiptOut",
    "AgentChoiceOut",
    "AgentNeedsStaffOut",
    "AgentTicketDraftOut",
    "AgentTicketIn",
    "AgentConversationTurnOut",
    "AgentTraceDecisionOut",
    "AgentTraceRefusalOut",
    "AgentTraceStepOut",
    "AgentTraceOut",
    "AgentTurnOut",
    "AgentConversationOut",
    "AgentConversationSummaryOut",
    "AgentActionOut",
    "PersonOut",
    "StatusOut",
    "OpenReviewOut",
    "StaffTicketRow",
    "StaffTicketPage",
    "BoardCard",
    "StaffTicketBoard",
    "ScopeTabOut",
    "ShareOut",
    "FlowDayOut",
    "AgeRowOut",
    "FindingOut",
    "TicketSummaryOut",
    "RoutingOut",
    "ProposedRunbookOut",
    "AiSummaryOut",
    "PlaceholderOut",
    "TicketCustomerOut",
    "TicketIncidentOut",
    "AgentStepOut",
    "StaffTicketDetail",
    "RevealOut",
    "AccessLogRowOut",
    "NotificationOut",
    "InboxOut",
    "PreferenceOut",
    "PreferenceIn",
    "LanguageIn",
    "LanguageOut",
    "MatrixCellOut",
    "EventOut",
    "ActionIn",
    "ActionOut",
    "ConditionClauseIn",
    "EventRuleIn",
    "EventRulePatch",
    "EventRuleDeleteIn",
    "EventRuleOut",
    "EventRuleRunOut",
    "ConditionEventOut",
    "ConditionPathOut",
    "ConditionCatalogOut",
    "IdleTimerIn",
    "IdleTimerPatch",
    "IdleTimerDeleteIn",
    "IdleTimerOut",
    "MatrixChangeIn",
    "MatrixIn",
    "DeliveryOut",
    "RetryIn",
    "RetryOut",
    "WebhookIn",
    "WebhookPatch",
    "WebhookOut",
    "CategoryOut",
    "CategoryCreate",
    "CategoryPatch",
    "CategoryReadinessOut",
    "SeedExampleIn",
    "GenerateSeedsIn",
    "SyntheticSeedOut",
    "SeedReviewSummaryOut",
    "GenerateCategorySeedsResponse",
    "ReviewDriftSweepIn",
    "ReviewDriftSweepOut",
    "CategoryEvalRunCreate",
    "CategoryEvalRunApply",
    "CategoryMetricsOut",
    "SampleMisclassificationOut",
    "EvalMetricsOut",
    "OptimizeCandidateOut",
    "OptimizeRoundOut",
    "CategoryEvalRunOut",
    "TagHealthRowOut",
    "TagPairOverlapOut",
    "TagsReportOut",
    "WorkflowTriggerOut",
    "WorkflowTriggerPreviewOut",
    "WorkflowTriggerIn",
    "WorkflowTriggerPatch",
    "WorkflowTriggerDeleteIn",
    "TeamOut",
    "MemberOut",
    "StaffOut",
    "UserTeamOut",
    "AccountOut",
    "BaseRoleIn",
    "TeamDetailOut",
    "TeamLoadOut",
    "WorkloadRowOut",
    "TeamFindingOut",
    "TeamWorkloadOut",
    "DepartmentFindingOut",
    "TeamsOverviewOut",
    "ReassignmentOut",
    "AssignedTicketOut",
    "ReassignTeamOut",
    "ReassignOptionsOut",
    "MembershipOut",
    "LeaveOut",
    "MyAvailabilityOut",
    "TeamPatch",
    "TakeIn",
    "ReassignIn",
    "AvailabilityIn",
    "LeaveIn",
    "PolicyOut",
    "HolidayOut",
    "CalendarOut",
    "DueOut",
    "PreviewOut",
    "ClockOut",
    "TicketSlaOut",
    "BreachOut",
    "PolicyIn",
    "PolicyPatch",
    "ReasonIn",
    "CalendarIn",
    "CalendarPatch",
    "HolidayIn",
    "PreviewIn",
    "PriorityIn",
    "BadgeClockOut",
    "SlaBadgeOut",
    "CommentIn",
    "CommentOut",
    "ReplyIn",
    "ReopenIn",
    "RatingIn",
    "RatingOut",
    "RequesterTicketRow",
    "RequesterTicketList",
    "ThreadCommentOut",
    "RequesterTicketOut",
    "ReopenOut",
    "AlertTicketOut",
    "AlertRowOut",
    "AlertEventOut",
    "SessionOut",
    "ActivityOut",
    "AlertDetailOut",
    "SummaryCellOut",
    "SummaryOut",
    "AssignIn",
    "NoteIn",
    "CloseIn",
    "ReasonIn",
    "GateValueOut",
    "GateOut",
    "GateChangeOut",
    "FlagOut",
    "RolloutOut",
    "CurrentThresholdsOut",
    "FlagOnIn",
    "GateChangeIn",
    "IncidentRowOut",
    "IncidentLinkOut",
    "BroadcastDeliveryOut",
    "BroadcastOut",
    "IncidentDetailOut",
    "CloseResultOut",
    "IncidentBannerOut",
    "ConfirmIn",
    "BroadcastIn",
    "DeclareIn",
    "ResolveIn",
    "LinksIn",
    "ArticleOut",
    "UserRefOut",
    "DraftOut",
    "ChunkPreviewOut",
    "DraftDiffOut",
    "AuthorityQueueItemOut",
    "BulkAllowedOut",
    "AuthorityLogOut",
    "GapTicketOut",
    "GapClusterOut",
    "GapReportOut",
    "GraphOverrideOut",
    "GraphEdgeOut",
    "RebuildRequestOut",
    "PageGraphOut",
    "AssociationOverrideOut",
    "DraftIn",
    "DraftPatchIn",
    "DraftReviewIn",
    "BulkAllowedIn",
    "GapDismissIn",
    "ComplianceOut",
    "WarnedOut",
    "SlaCellOut",
    "SlaExcludedOut",
    "SlaReportOut",
    "SlaTicketOut",
    "SlaTicketPageOut",
    "MemberRowOut",
    "TeamReportOut",
    "ReviewerRowOut",
    "ReviewerReportOut",
    "RefusalWeekOut",
    "GapClosureOut",
    "GraphHealthOut",
    "KbReportOut",
    "CsatLineOut",
    "CsatTeamOut",
    "LowRatingOut",
    "CsatReportOut",
    "AgreementReportOut",
    "GateValueReportOut",
    "RunbookOut",
    "RunbookExecutionOut",
    "RunbookPanelOut",
    "LinkedServerOut",
    "TicketRunbooksOut",
    "ExecuteIn",
    "ExecutionResolveIn",
    "RunbookIn",
    "RunbookChangeIn",
    "ProjectOut",
    "AddressOut",
    "AttachmentOut",
    "ServerOut",
    "ServerDetailOut",
    "VolumeOut",
    "SubnetOut",
    "PortOut",
    "RuleOut",
    "SecurityGroupOut",
    "SecurityGroupDetailOut",
    "NetworkOut",
    "NetworkDetailOut",
    "AlertOut",
    "MatcherOut",
    "SilenceOut",
    "MetricEntryOut",
    "DatasetEntryOut",
    "FieldEntryOut",
    "CatalogOut",
    "SeriesOut",
    "OwnMetricAnswerOut",
    "MetricAnswerOut",
    "LogLineOut",
    "OwnLogAnswerOut",
    "LogAnswerOut",
    "SpanOut",
    "OwnTraceAnswerOut",
    "TraceAnswerOut",
    "InfraQuerySentOut",
    "InfraQueryReceiptOut",
    "MetricQueryIn",
    "PromQLIn",
    "LogSearchIn",
    "TraceSearchIn",
    "StaffChangeIn",
    "SoftRebootIn",
    "MySoftRebootIn",
    "AttachVolumeIn",
    "SecurityRuleIn",
    "SecurityRuleRemoveIn",
    "InfraChangeOut",
    "CustomerIn",
    "CustomerPatch",
    "CustomerOut",
    "DomainOut",
    "CustomerListingOut",
    "CueResourceIn",
    "CueOut",
    "TicketResourceOut",
    "CueRunOut",
    "CueProfilesOut",
    "CategoryCuesIn",
    "CategoryCuesOut",
    "CueTemplateDetailOut",
    "OfferedCueOut",
    "TicketCuesOut",
    "SolvedResolutionOut",
    "SolvedOutcomeOut",
    "SolvedTicketOut",
    "SolvedBeforeOut",
    "HelpedOut",
    "BriefRefOut",
    "BriefLineOut",
    "BriefOut",
    "BriefCardOut",
    "BriefFeedbackIn",
    "ReplyDraftIn",
    "ReplyDraftSourceOut",
    "ReplyDraftOut",
    "ShadowPickOut",
    "ShadowRecordOut",
    "LiveResultsOut",
    "PlanEvaluationOut",
    "PlanPreviewOut",
    "PlanReadinessOut",
    "PlanOut",
    "PlanIntentionOut",
    "LoopScoreOut",
    "PlanLoopRunOut",
    "BeliefOut",
    "PlanCatalogOut",
    "PlanIn",
    "PlanVersionIn",
    "PlanReasonIn",
    "PlanLoopIn",
    "ResourcePickIn",
    "ResourcePickOut",
    "HelpBoxIn",
    "HelpBoxOut",
    "BranchReadinessOut",
    "AutomationOut",
    "RolloutReportOut",
    "SecurityKindOut",
    "SecurityReportOut",
    "IncidentReportOut",
    "ChannelRowOut",
    "NotificationReportOut",
    "FixCountsOut",
    "RunbookDayOut",
    "RunbookRowOut",
    "WaitingFixOut",
    "RunbookReportOut",
    "DepartmentRefOut",
    "UserOut",
    "PermissionOut",
    "RoleOut",
    "AssignmentOut",
    "SourceOut",
    "ScopeOut",
    "EffectivePermissionOut",
    "PersonAccessOut",
    "ExplainOut",
    "HolderOut",
    "DepartmentOut",
    "ImportRowOut",
    "ImportOut",
    "PersonRecordOut",
    "ReviewItemOut",
    "CampaignOut",
    "CampaignDetailOut",
    "DepartmentTicketOut",
    "RoleIn",
    "RolePatchIn",
    "GrantIn",
    "ExtendIn",
    "DepartmentIn",
    "DepartmentPatchIn",
    "DepartmentMoveIn",
    "ImportIn",
    "ProfileIn",
    "ProvisionIn",
    "CampaignIn",
    "DecideIn",
]

ENUMS = {
    "PIILevel": ["routine", "sensitive", "critical", "mask_failed"],
    "Branch": ["auto_route", "hitl", "block", "escalate"],
    "ReviewQueue": [
        "pii_verify",
        "low_confidence",
        "injection",
        "mask_failed",
        "runbook_approval",
    ],
    "ReviewAction": ["approve", "edit_and_send", "reject", "reroute", "escalate"],
    "Verdict": ["correct", "wrong", "partial", "not_applicable"],
    "UserRole": ["employee", "technician", "manager", "security"],
    "Capability": ["workflow_admin", "kb_editor", "incident_manager"],
    "RiskTier": ["low", "medium", "high"],
    "ChatState": ["thinking", "with_support"],
    "CommentState": ["shown", "checking", "discarded"],
    "TeamStrategy": ["round_robin", "least_loaded"],
    "Priority": ["P1", "P2", "P3", "P4"],
    "IncidentStatus": ["proposed", "confirmed", "dismissed", "resolved", "closed"],
    "IncidentStage": ["investigating", "identified", "monitoring", "resolved"],
    "DraftKind": ["create", "edit", "retire"],
    "DraftState": ["draft", "in_review", "changes_requested", "published", "withdrawn", "conflict"],
    "GapLabel": ["gap", "update"],
    "GapState": ["open", "drafted", "dismissed"],
    "ReassignReason": [
        "wrong_team",
        "workload",
        "skill",
        "leave",
        "escalation",
        "requester_request",
        "other",
    ],
    "RecipientKind": [
        "requester",
        "assignee",
        "team_lead",
        "team_members",
        "manager",
        "security",
        "workflow_admins",
        "kb_editors",
        "incident_managers",
        "approver",
        "linked_requesters",
        "previous_assignee",
        "subject",
    ],
    "ScopeKind": ["global", "team", "department"],
    "PersonStatus": ["invited", "active", "suspended", "deactivated"],
    "NoAnswer": ["revoke", "flag"],
    "ReviewDecisionKind": ["keep", "revoke"],
    "ExecutorKind": ["keycloak", "n8n", "mock"],
    "TargetRule": ["reporter", "any"],
    "RunbookRisk": ["low", "high"],
}


def emit_enum(name: str, values: list[str]) -> str:
    members = " | ".join(f'"{v}"' for v in values)
    return f"export type {name} = {members};\n"


def emit_json_schema(model_name: str) -> str:
    """Pull the Pydantic JSON schema and render a minimal TS interface.

    Kept deliberately simple (no external json-schema-to-ts dependency) —
    this repo's schemas are flat enough that a small hand-rolled mapper
    is more maintainable than a heavy codegen dependency.
    """
    model = _models()[model_name]
    schema = model.model_json_schema(
        mode="serialization" if model_name.endswith("Out") else "validation"
    )
    return _schema_to_ts(model_name, schema)


type JsonSchema = dict[str, Any]


def _models() -> dict[str, type[BaseModel]]:
    """Each schema lives in the module that uses it, so gather them by name."""
    from apps.accounts import (
        request_schema as accounts_request,
        response_schema as accounts_response,
    )
    from apps.agent import request_schema as agent_request, response_schema as agent_response
    from apps.categories import (
        request_schema as categories_request,
        response_schema as categories_response,
    )
    from apps.chat import response_schema as chat_response
    from apps.incidents import (
        request_schema as incidents_request,
        response_schema as incidents_response,
    )
    from apps.infra import request_schema as infra_request, response_schema as infra_response
    from apps.itsm_mock import request_schema as itsm_request, response_schema as itsm_response
    from apps.kb import request_schema as kb_request, response_schema as kb_response
    from apps.lifecycle import (
        request_schema as lifecycle_request,
        response_schema as lifecycle_response,
    )
    from apps.notifications import (
        request_schema as notifications_request,
        response_schema as notifications_response,
    )
    from apps.requester import (
        request_schema as requester_request,
        response_schema as requester_response,
    )
    from apps.plans import request_schema as plans_request, response_schema as plans_response
    from apps.reports import response_schema as reports_response
    from apps.rollout import (
        request_schema as rollout_request,
        response_schema as rollout_response,
    )
    from apps.security import (
        request_schema as security_request,
        response_schema as security_response,
    )
    from apps.sla import request_schema as sla_request, response_schema as sla_response
    from apps.teams import request_schema as teams_request, response_schema as teams_response
    from apps.tickets import request_schema, response_schema as tickets_response
    from apps.tickets.domain import router
    from infrastructure import dtos

    modules = (
        request_schema,
        router,
        dtos,
        chat_response,
        agent_request,
        agent_response,
        tickets_response,
        notifications_request,
        notifications_response,
        categories_request,
        categories_response,
        teams_request,
        teams_response,
        sla_request,
        sla_response,
        requester_request,
        requester_response,
        security_request,
        security_response,
        rollout_request,
        rollout_response,
        incidents_request,
        incidents_response,
        kb_request,
        kb_response,
        reports_response,
        itsm_request,
        itsm_response,
        infra_request,
        infra_response,
        accounts_request,
        accounts_response,
        lifecycle_request,
        lifecycle_response,
        plans_request,
        plans_response,
    )
    found: dict[str, type[BaseModel]] = {}
    for name in MODELS:
        for module in modules:
            candidate = getattr(module, name, None)
            if isinstance(candidate, type) and issubclass(candidate, BaseModel):
                found[name] = candidate
                break
    return found


PY_TO_TS = {
    "string": "string",
    "integer": "number",
    "number": "number",
    "boolean": "boolean",
    "object": "Record<string, unknown>",
}


def _ts_type(prop: JsonSchema, defs: JsonSchema) -> str:
    if "$ref" in prop:
        return prop["$ref"].split("/")[-1]
    if "anyOf" in prop:
        parts = [_ts_type(p, defs) for p in prop["anyOf"] if p.get("type") != "null"]
        parts = parts or ["unknown"]
        out = " | ".join(dict.fromkeys(parts))
        if any(p.get("type") == "null" for p in prop["anyOf"]):
            out += " | null"
        return out
    if prop.get("type") == "array":
        item = _ts_type(prop.get("items", {}), defs)
        return f"({item})[]" if " | " in item else f"{item}[]"
    if "enum" in prop:
        return " | ".join(f'"{v}"' for v in prop["enum"])
    if "const" in prop:
        return f'"{prop["const"]}"'
    if prop.get("type") == "object" and isinstance(prop.get("additionalProperties"), dict):
        return f"Record<string, {_ts_type(prop['additionalProperties'], defs)}>"
    return PY_TO_TS.get(prop.get("type", ""), "unknown")


def _schema_to_ts(name: str, schema: JsonSchema) -> str:
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    lines = [f"export interface {name} {{"]
    for field, prop in props.items():
        opt = "" if field in required else "?"
        lines.append(f"  {field}{opt}: {_ts_type(prop, schema.get('$defs', {}))};")
    lines.append("}\n")
    return "\n".join(lines)


def main() -> None:
    repo_root = Path(__file__).resolve().parents[3]

    chunks = [
        "// AUTO-GENERATED by services/core-api/scripts/gen_typescript.py",
        "// DO NOT EDIT BY HAND. Run: uv run --package core-api python "
        "services/core-api/scripts/gen_typescript.py",
        "",
    ]

    for name, values in ENUMS.items():
        chunks.append(emit_enum(name, values))

    from apps.tickets.domain.router import ReasonCode

    chunks.append(emit_enum("ReasonCode", [code.value for code in ReasonCode]))

    from apps.accounts.models import Language
    from apps.agent import models as agent_models
    from apps.lifecycle.domain.vocabulary import ActionCode, Position, Stage
    from apps.teams.domain.workload import TeamFindingCode
    from apps.tickets.domain.insights import FindingCode, FindingTone
    from apps.tickets.models import BoardColumn
    from apps.tickets.services.catch_up import BriefCardState
    from apps.tickets.services.solved_before import SolvedBeforeBand, SolvedBeforeState

    for enum in (
        SolvedBeforeState,
        BriefCardState,
        SolvedBeforeBand,
        Language,
        ActionCode,
        Position,
        Stage,
        BoardColumn,
        FindingCode,
        FindingTone,
        TeamFindingCode,
        agent_models.AgentSurface,
        agent_models.AgentTurnState,
        agent_models.AgentStepOutcome,
        agent_models.AgentConversationState,
        agent_models.AgentActionKind,
        agent_models.AgentActionState,
    ):
        chunks.append(emit_enum(enum.__name__, [member.value for member in enum]))

    from apps.plans.domain.vocabulary import Goal

    chunks.append(emit_enum(Goal.__name__, [member.value for member in Goal]))

    from apps.infra.domain.changes import InfraChange, InfraResource
    from apps.infra.domain.resources import AlertResource
    from apps.infra.domain.vocabulary import (
        Concern,
        CueChange,
        CueRunOutcome,
        CueStatus,
        HelpProblem,
        InfraRefusal,
        QueryCheck,
        ResourceKind,
        ResourceSource,
    )
    from apps.infra.models import (
        CustomerLookup,
        CustomerTier,
        InfraBackend,
        InfraOutcome,
        InfraQueryKind,
    )

    for infra_enum in (
        CustomerTier,
        CustomerLookup,
        InfraChange,
        InfraResource,
        CueRunOutcome,
        CueStatus,
        Concern,
        CueChange,
        ResourceKind,
        ResourceSource,
        HelpProblem,
        AlertResource,
        InfraBackend,
        InfraQueryKind,
        InfraOutcome,
        InfraRefusal,
        QueryCheck,
    ):
        chunks.append(emit_enum(infra_enum.__name__, [m.value for m in infra_enum]))

    for model_name in MODELS:
        chunks.append(emit_json_schema(model_name))

    # The discriminated union itself (infrastructure.dtos.LLMProposal /
    # LLMProposalEnvelope) isn't one of MODELS above — model_json_schema()
    # on the RootModel wrapper doesn't flatten into a plain interface the
    # way the three concrete variants do. Emit it directly instead of
    # letting AIRunResponse.proposal reference an undefined type.
    chunks.append(
        "export type LLMProposal =\n"
        "  | NoRunbookProposal\n"
        "  | RunbookProposal\n"
        "  | InsufficientContext;\n\n"
        "export type LLMProposalEnvelope = LLMProposal;\n"
    )

    for app in FRONTENDS:
        out_path = repo_root / "services" / app / "lib/types/generated.ts"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(chunks))
        print(f"wrote {out_path}")


if __name__ == "__main__":
    # core-api root, so `apps` and `infrastructure` resolve as a bare script.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    # TicketIn is a Ninja Schema, and Ninja reads Django settings on import.
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")
    import django

    django.setup()
    main()
