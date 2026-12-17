"""LangGraph workflow orchestrating CloudSaver:
analyze -> assess_risk -> build_plan -> approval_gate (HITL interrupt) -> execute_actions -> finalize.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict
from uuid import uuid4

import pandas as pd
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from cloudsaver.analyzer import analyze_dataframes
from cloudsaver.config import format_inr
from cloudsaver.database import SavingsDatabase
from cloudsaver.llm import assess_finding_with_rag, draft_owner_email, resolve_llm_provider
from cloudsaver.models import (
    ApprovalStatus,
    AuditSummary,
    EmailDraft,
    Finding,
    PlanItem,
    RemediationTask,
)
from cloudsaver.planner import build_project_plan
from cloudsaver.rag import PolicyRetriever


class CloudSaverState(TypedDict, total=False):
    run_id: str
    reference_date: str
    inactive_days_threshold: int
    low_cpu_percent_threshold: float
    llm_mode_override: str
    db_path: str

    users_records: list[dict[str, Any]]
    cloud_records: list[dict[str, Any]]

    total_users_scanned: int
    total_cloud_resources_scanned: int
    total_monthly_spend_inr: float
    planned_monthly_saving_inr: float
    planned_annual_saving_inr: float

    findings: list[dict[str, Any]]
    plan_items: list[dict[str, Any]]
    approval_decisions: dict[str, dict[str, str]]

    emails: list[dict[str, Any]]
    tasks: list[dict[str, Any]]
    summary: dict[str, Any]
    status: str


def _node_analyze(state: CloudSaverState) -> dict[str, Any]:
    users_df = pd.DataFrame(state.get("users_records", []))
    cloud_df = pd.DataFrame(state.get("cloud_records", []))
    analysis = analyze_dataframes(
        users_df=users_df,
        cloud_df=cloud_df,
        reference_date=state.get("reference_date") or None,
        inactive_days_threshold=state.get("inactive_days_threshold"),
        low_cpu_percent_threshold=state.get("low_cpu_percent_threshold"),
    )
    return {
        "reference_date": analysis.reference_date,
        "total_users_scanned": analysis.total_users_scanned,
        "total_cloud_resources_scanned": analysis.total_cloud_resources_scanned,
        "total_monthly_spend_inr": analysis.total_monthly_spend_inr,
        "planned_monthly_saving_inr": analysis.planned_monthly_saving_inr,
        "planned_annual_saving_inr": analysis.planned_annual_saving_inr,
        "findings": [f.model_dump() for f in analysis.findings],
        "status": "ANALYZED",
    }


def _node_assess_risk(state: CloudSaverState) -> dict[str, Any]:
    retriever = PolicyRetriever()
    mode_override = (state.get("llm_mode_override") or "").lower()
    if mode_override == "offline":
        provider_name, llm_client = "offline-policy-engine", None
    else:
        provider_name, llm_client = resolve_llm_provider()

    assessed: list[dict[str, Any]] = []
    for raw_f in state.get("findings", []):
        finding = Finding.model_validate(raw_f)
        chunks = retriever.retrieve_for_finding(finding, top_k=3)
        enriched = assess_finding_with_rag(
            finding=finding,
            policy_chunks=chunks,
            provider_name=provider_name,
            llm_client=llm_client,
        )
        assessed.append(enriched.model_dump())

    return {"findings": assessed, "status": "RISK_ASSESSED"}


def _node_build_plan(state: CloudSaverState) -> dict[str, Any]:
    findings = [Finding.model_validate(f) for f in state.get("findings", [])]
    plan_items = build_project_plan(findings=findings, reference_date=state.get("reference_date"))

    run_id = state["run_id"]
    total_spend = float(state.get("total_monthly_spend_inr", 0.0))
    planned_monthly = float(state.get("planned_monthly_saving_inr", 0.0))
    planned_annual = float(state.get("planned_annual_saving_inr", 0.0))
    waste_pct = round((planned_monthly / total_spend) * 100, 1) if total_spend > 0 else 0.0

    licence_count = sum(1 for f in findings if f.entity_type == "user_licence")
    cloud_count = sum(1 for f in findings if f.entity_type == "cloud_resource")

    wave_breakdown: dict[str, dict[str, float | int]] = {}
    for p in plan_items:
        bucket = wave_breakdown.setdefault(p.wave, {"count": 0, "monthly_saving_inr": 0.0})
        bucket["count"] = int(bucket["count"]) + 1
        bucket["monthly_saving_inr"] = round(
            float(bucket["monthly_saving_inr"]) + p.estimated_monthly_saving_inr, 2
        )

    cat_breakdown: dict[str, float] = {}
    for f in findings:
        cat_breakdown[f.category] = round(
            cat_breakdown.get(f.category, 0.0) + f.estimated_monthly_saving_inr, 2
        )

    summary = AuditSummary(
        run_id=run_id,
        created_at=datetime.now().isoformat(timespec="seconds"),
        reference_date=state.get("reference_date", ""),
        total_users_scanned=int(state.get("total_users_scanned", 0)),
        total_cloud_resources_scanned=int(state.get("total_cloud_resources_scanned", 0)),
        total_monthly_spend_inr=total_spend,
        total_findings=len(findings),
        licence_findings_count=licence_count,
        cloud_findings_count=cloud_count,
        planned_monthly_saving_inr=planned_monthly,
        planned_annual_saving_inr=planned_annual,
        potential_waste_pct=waste_pct,
        approved_monthly_saving_inr=0.0,
        achieved_monthly_saving_inr=0.0,
        wave_breakdown=wave_breakdown,
        category_breakdown=cat_breakdown,
    )

    if state.get("db_path"):
        db = SavingsDatabase(state["db_path"])
        db.save_audit_run(summary=summary, findings=findings, plan_items=plan_items)

    return {
        "plan_items": [p.model_dump() for p in plan_items],
        "summary": summary.model_dump(),
        "status": "AWAITING_APPROVAL",
    }


def _node_approval_gate(state: CloudSaverState) -> dict[str, Any]:
    """Pause the LangGraph execution with ``interrupt()`` until human decisions arrive."""
    plan_items = [PlanItem.model_validate(p) for p in state.get("plan_items", [])]

    # LangGraph HITL interrupt: graph pauses right here and waits for Command(resume=...)
    human_response = interrupt(
        {
            "run_id": state["run_id"],
            "total_items": len(plan_items),
            "planned_monthly_saving_inr": state.get("planned_monthly_saving_inr", 0.0),
            "message": "Human approval required before drafting owner emails or creating tasks.",
        }
    )

    decisions_raw: dict[str, dict[str, str]] = {}
    if isinstance(human_response, dict):
        decisions_raw = human_response.get("decisions", human_response)

    updated_plan: list[dict[str, Any]] = []
    db_updates: dict[str, tuple[ApprovalStatus, str]] = {}

    for item in plan_items:
        dec = decisions_raw.get(item.plan_item_id, {})
        raw_status = str(dec.get("status", "REJECTED")).upper()
        status: ApprovalStatus = (
            raw_status if raw_status in {"APPROVED", "REJECTED", "PENDING"} else "REJECTED"  # type: ignore[assignment]
        )
        note = str(dec.get("note", ""))
        updated_item = item.model_copy(update={"approval_status": status, "decision_note": note})
        updated_plan.append(updated_item.model_dump())
        db_updates[item.plan_item_id] = (status, note)

    if state.get("db_path"):
        db = SavingsDatabase(state["db_path"])
        db.update_plan_approvals(run_id=state["run_id"], decisions=db_updates)

    return {
        "plan_items": updated_plan,
        "approval_decisions": decisions_raw,
        "status": "APPROVED_READY_TO_ACT",
    }


def _execute_for_approved_items(
    run_id: str,
    findings: list[Finding],
    plan_items: list[PlanItem],
    llm_mode_override: str = "",
    db_path: str = "",
) -> tuple[list[EmailDraft], list[RemediationTask]]:
    """Safety-enforced action executor: acts ONLY on items where approval_status == 'APPROVED'."""
    finding_map = {f.finding_id: f for f in findings}
    if llm_mode_override.lower() == "offline":
        provider_name, llm_client = "offline-policy-engine", None
    else:
        provider_name, llm_client = resolve_llm_provider()

    emails: list[EmailDraft] = []
    tasks: list[RemediationTask] = []

    for item in plan_items:
        # Hard safety check: never draft/dispatch emails or tasks unless APPROVED
        if item.approval_status != "APPROVED":
            continue
        finding = finding_map.get(item.finding_id)
        if finding is None:
            continue

        email_draft = draft_owner_email(
            finding=finding,
            plan_item=item,
            provider_name=provider_name,
            llm_client=llm_client,
        )
        emails.append(email_draft)

        priority = (
            "High"
            if item.wave_number == 1
            else ("Medium" if item.wave_number == 2 else "Low")
        )
        task = RemediationTask(
            task_id=f"TSK-{finding.finding_id.split('-')[-1]}",
            finding_id=finding.finding_id,
            plan_item_id=item.plan_item_id,
            title=f"[{item.wave}] {finding.recommended_target}: {finding.entity_name}",
            description=(
                f"{finding.recommended_action}\n\n"
                f"Risk: {finding.risk_level} | Policy Tier: {finding.approval_tier}\n"
                f"Expected Saving: {format_inr(finding.estimated_monthly_saving_inr)}/month\n"
                f"AI Rationale: {finding.ai_explanation}"
            ),
            wave=item.wave,
            owner_name=item.owner_name,
            owner_email=item.owner_email,
            priority=priority,  # type: ignore[arg-type]
            deadline=item.deadline,
            estimated_monthly_saving_inr=finding.estimated_monthly_saving_inr,
            realized_monthly_saving_inr=0.0,
            status="OPEN",
            created_at=datetime.now().isoformat(timespec="seconds"),
        )
        tasks.append(task)

    if db_path:
        db = SavingsDatabase(db_path)
        db.save_execution_outputs(run_id=run_id, tasks=tasks, emails=emails, run_status="EXECUTED")

    return emails, tasks


def _node_execute_actions(state: CloudSaverState) -> dict[str, Any]:
    findings = [Finding.model_validate(f) for f in state.get("findings", [])]
    plan_items = [PlanItem.model_validate(p) for p in state.get("plan_items", [])]

    emails, tasks = _execute_for_approved_items(
        run_id=state["run_id"],
        findings=findings,
        plan_items=plan_items,
        llm_mode_override=state.get("llm_mode_override", ""),
        db_path=state.get("db_path", ""),
    )
    return {
        "emails": [e.model_dump() for e in emails],
        "tasks": [t.model_dump() for t in tasks],
        "status": "EXECUTED",
    }


def _node_finalize(state: CloudSaverState) -> dict[str, Any]:
    summary_raw = dict(state.get("summary", {}))
    plan_items = [PlanItem.model_validate(p) for p in state.get("plan_items", [])]
    tasks = [RemediationTask.model_validate(t) for t in state.get("tasks", [])]

    approved_saving = round(
        sum(p.estimated_monthly_saving_inr for p in plan_items if p.approval_status == "APPROVED"),
        2,
    )
    achieved_saving = round(sum(t.realized_monthly_saving_inr for t in tasks), 2)
    summary_raw["approved_monthly_saving_inr"] = approved_saving
    summary_raw["achieved_monthly_saving_inr"] = achieved_saving
    return {"summary": summary_raw, "status": "COMPLETED"}


def build_cloudsaver_graph(checkpointer: MemorySaver | None = None):
    """Compile the CloudSaver LangGraph StateGraph with HITL checkpointing."""
    cp = checkpointer or MemorySaver()
    builder = StateGraph(CloudSaverState)

    builder.add_node("analyze", _node_analyze)
    builder.add_node("assess_risk", _node_assess_risk)
    builder.add_node("build_plan", _node_build_plan)
    builder.add_node("approval_gate", _node_approval_gate)
    builder.add_node("execute_actions", _node_execute_actions)
    builder.add_node("finalize", _node_finalize)

    builder.add_edge(START, "analyze")
    builder.add_edge("analyze", "assess_risk")
    builder.add_edge("assess_risk", "build_plan")
    builder.add_edge("build_plan", "approval_gate")
    builder.add_edge("approval_gate", "execute_actions")
    builder.add_edge("execute_actions", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=cp)


def start_audit_workflow(
    users_df: pd.DataFrame,
    cloud_df: pd.DataFrame,
    reference_date: str = "",
    inactive_days_threshold: int = 60,
    low_cpu_percent_threshold: float = 5.0,
    llm_mode_override: str = "",
    db_path: str = "",
    run_id: str | None = None,
    checkpointer: MemorySaver | None = None,
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Run Phase 1 of CloudSaver up to the LangGraph HITL interrupt gate."""
    cp = checkpointer or MemorySaver()
    graph = build_cloudsaver_graph(checkpointer=cp)
    rid = run_id or f"RUN-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}"
    config = {"configurable": {"thread_id": rid}}

    initial_state: CloudSaverState = {
        "run_id": rid,
        "reference_date": reference_date,
        "inactive_days_threshold": inactive_days_threshold,
        "low_cpu_percent_threshold": low_cpu_percent_threshold,
        "llm_mode_override": llm_mode_override,
        "db_path": db_path,
        "users_records": users_df.to_dict(orient="records"),
        "cloud_records": cloud_df.to_dict(orient="records"),
    }
    result = graph.invoke(initial_state, config=config)
    return graph, config, result


def resume_approval_workflow(
    graph: Any,
    thread_config: dict[str, Any],
    decisions: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Resume the interrupted LangGraph workflow with human approve/reject decisions."""
    return graph.invoke(Command(resume={"decisions": decisions}), config=thread_config)


def execute_approved_from_db(
    run_id: str,
    decisions: dict[str, dict[str, str]],
    db_path: str,
    llm_mode_override: str = "",
) -> dict[str, Any]:
    """Fallback executor when resuming an audit loaded directly from SQLite after app reload."""
    db = SavingsDatabase(db_path)
    db_updates: dict[str, tuple[ApprovalStatus, str]] = {}
    for pid, dec in decisions.items():
        st_val = str(dec.get("status", "REJECTED")).upper()
        status: ApprovalStatus = st_val if st_val in {"APPROVED", "REJECTED", "PENDING"} else "REJECTED"  # type: ignore[assignment]
        db_updates[pid] = (status, str(dec.get("note", "")))
    db.update_plan_approvals(run_id=run_id, decisions=db_updates)

    bundle = db.load_run_bundle(run_id)
    if bundle is None:
        raise ValueError(f"Audit run {run_id} not found in database.")

    emails, tasks = _execute_for_approved_items(
        run_id=run_id,
        findings=bundle["findings"],
        plan_items=bundle["plan_items"],
        llm_mode_override=llm_mode_override,
        db_path=db_path,
    )
    updated_bundle = db.load_run_bundle(run_id)
    assert updated_bundle is not None
    return {
        "run_id": run_id,
        "summary": updated_bundle["summary"].model_dump(),
        "findings": [f.model_dump() for f in updated_bundle["findings"]],
        "plan_items": [p.model_dump() for p in updated_bundle["plan_items"]],
        "emails": [e.model_dump() for e in emails],
        "tasks": [t.model_dump() for t in tasks],
        "status": "COMPLETED",
    }
