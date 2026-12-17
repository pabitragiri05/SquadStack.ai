"""LLM reasoning, risk narrative, and owner email generation with offline fallback.

Strict boundary: This module NEVER calculates or alters savings amounts.
It receives deterministic pandas numbers + retrieved RAG policy chunks and produces:
1. Plain-English risk explanations and policy-grounded risk levels.
2. Polite, actionable owner confirmation emails (generated only after approval).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from cloudsaver.config import format_inr, get_settings
from cloudsaver.models import EmailDraft, Finding, PlanItem, PolicyChunk, RiskLevel


class LLMRiskDecision(BaseModel):
    """Structured output schema enforced when calling an LLM for risk assessment."""

    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    plain_english_explanation: str = Field(
        description="2-3 concise sentences explaining why flagged, exact numbers observed, and risk."
    )
    policy_reason: str = Field(
        description="How the retrieved client IT/FinOps policy applies to this item."
    )


class LLMEmailContent(BaseModel):
    """Structured email output schema."""

    subject: str
    body: str


def resolve_llm_provider() -> tuple[str, Any | None]:
    """Detect whether a live LLM provider is available or fall back to offline engine."""
    settings = get_settings()
    mode = settings.llm_mode

    if mode == "offline":
        return "offline-policy-engine", None

    if mode in {"auto", "gemini"} and settings.google_api_key:
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI

            client = ChatGoogleGenerativeAI(
                model=settings.gemini_model,
                google_api_key=settings.google_api_key,
                temperature=0.1,
            )
            return f"gemini:{settings.gemini_model}", client
        except Exception:
            if mode == "gemini":
                return "offline-policy-engine", None

    if mode in {"auto", "groq"} and settings.groq_api_key:
        try:
            from langchain_core.language_models import BaseChatModel  # noqa: F401
            from groq import Groq  # noqa: F401
        except Exception:
            pass

    if mode in {"auto", "openai"} and settings.openai_api_key:
        try:
            from langchain_openai import ChatOpenAI  # type: ignore

            client = ChatOpenAI(
                model=settings.openai_model,
                api_key=settings.openai_api_key,
                temperature=0.1,
            )
            return f"openai:{settings.openai_model}", client
        except Exception:
            pass

    return "offline-policy-engine", None


def _determine_policy_risk_and_tier(
    finding: Finding,
    policy_chunks: list[PolicyChunk],
) -> tuple[RiskLevel, str, bool]:
    """Apply deterministic policy guardrails before/alongside LLM interpretation."""
    ev = finding.evidence
    saving = finding.estimated_monthly_saving_inr
    job_title = str(ev.get("job_title", "")).lower()
    tags = str(ev.get("tags", "")).lower()
    env = finding.environment_or_dept.lower()
    vip = bool(ev.get("vip_flag"))
    legal_hold = bool(ev.get("legal_hold"))

    risk: RiskLevel = finding.risk_level
    requires_exec = False

    # Enforce IT Governance & Cloud FinOps Policy overrides
    if legal_hold or "legal-hold" in tags:
        risk = "HIGH"
        requires_exec = True
    elif vip or any(k in job_title for k in ("ceo", "cfo", "cto", "vp", "executive assistant")):
        risk = "HIGH"
        requires_exec = True
    elif finding.entity_type == "cloud_resource" and env in {"prod", "production"}:
        if finding.category in {"cloud_idle_vm", "cloud_idle_app_service"}:
            risk = "HIGH"
        else:
            risk = "MEDIUM"
        requires_exec = False
    elif finding.category == "licence_departed" and not legal_hold:
        risk = "LOW"
    elif finding.category == "cloud_unattached_ip":
        risk = "LOW"
    elif finding.category == "cloud_orphaned_disk" and env not in {"prod", "production"}:
        risk = "LOW"
    elif finding.category == "licence_dormant":
        days = ev.get("days_since_signin") or 0
        risk = "LOW" if days >= 90 and not vip else "MEDIUM"

    # Approval tier per approval_escalation.md
    if saving > 25000 or vip or legal_hold or requires_exec:
        tier = "Tier 3 (VP / Finance + Dept Head)"
        requires_exec = True
    elif saving > 10000 or (finding.entity_type == "cloud_resource" and env in {"prod", "production"}):
        tier = "Tier 2 (Owner + IT Director)"
    else:
        tier = "Tier 1 (IT Ops Manager)"

    return risk, tier, requires_exec


def _offline_explain_finding(finding: Finding, risk: RiskLevel, citations: list[str]) -> str:
    """Generate crisp, plain-English explanation grounded in deterministic evidence & policy."""
    ev = finding.evidence
    saving_str = format_inr(finding.estimated_monthly_saving_inr)
    citation_note = f" Policy check: {citations[0]}." if citations else ""

    if finding.category == "licence_departed":
        if ev.get("legal_hold"):
            return (
                f"Hold for Legal review: {finding.entity_name} departed the company, but this "
                f"{finding.current_sku_or_type} account ({saving_str}/mo) carries a Legal Hold tag "
                f"and must not be stripped without Compliance sign-off.{citation_note}"
            )
        return (
            f"Safe to remove (Quick Win): {finding.entity_name} ({ev.get('job_title', 'Staff')}) "
            f"has left the company ({ev.get('employment_status')}), yet their paid "
            f"{finding.current_sku_or_type} licence remains active, wasting {saving_str}/month.{citation_note}"
        )

    if finding.category == "licence_dormant":
        days = ev.get("days_since_signin", "60+")
        if ev.get("vip_flag"):
            return (
                f"Check first — Executive/VIP protection: {finding.entity_name} "
                f"({ev.get('job_title', 'VIP')}) shows {days} days since last interactive sign-in on "
                f"{finding.current_sku_or_type} ({saving_str}/mo). Confirm delegated access or travel before touching.{citation_note}"
            )
        return (
            f"Verify inactivity before reclaiming: {finding.entity_name} ({finding.environment_or_dept}) "
            f"has not signed in for {days} days (last login: {ev.get('last_sign_in_date')}). "
            f"Confirm with {finding.owner_name} to save {saving_str}/month.{citation_note}"
        )

    if finding.category == "licence_overlicensed":
        apps = ", ".join(ev.get("apps_used") or ["Outlook"])
        target_sku = ev.get("target_sku", "Exchange Online Plan 1")
        if ev.get("vip_flag") or risk == "HIGH":
            return (
                f"Check first before downgrading: {finding.entity_name} ({ev.get('job_title')}) uses only "
                f"{apps} on {finding.current_sku_or_type}, but their role may rely silently on Defender/Purview "
                f"security features. Potential saving: {saving_str}/month.{citation_note}"
            )
        return (
            f"Over-licensed user: {finding.entity_name} holds {finding.current_sku_or_type} "
            f"({format_inr(finding.current_monthly_cost_inr)}/mo) but only uses {apps}. "
            f"Downgrading to {target_sku} saves {saving_str}/month with zero email disruption.{citation_note}"
        )

    if finding.category == "cloud_orphaned_disk":
        return (
            f"Safe cleanup candidate: Managed disk '{finding.entity_name}' in {finding.environment_or_dept} "
            f"has been unattached for {ev.get('days_idle', 0)} days, incurring {saving_str}/month "
            f"with no connected VM. Snapshot and delete after owner confirmation.{citation_note}"
        )

    if finding.category == "cloud_unattached_ip":
        return (
            f"Quick Win cleanup: Static Public IP '{finding.entity_name}' in {finding.environment_or_dept} "
            f"is unattached to any VM or load balancer, costing {saving_str}/month unnecessarily.{citation_note}"
        )

    if finding.category == "cloud_idle_vm":
        avg_cpu = ev.get("avg_cpu_percent", 0.0)
        max_cpu = ev.get("max_cpu_percent", 0.0)
        env = finding.environment_or_dept
        if risk == "HIGH":
            return (
                f"Check Production owner first: '{finding.entity_name}' ({env}) averaged only {avg_cpu:.1f}% CPU "
                f"(peak {max_cpu:.1f}%), suggesting potential over-provisioning or DR standby duty. "
                f"Do not stop without Infrastructure Lead approval; right-sizing could save {saving_str}/month.{citation_note}"
            )
        return (
            f"Idle {env} server: '{finding.entity_name}' averaged {avg_cpu:.1f}% CPU (peak {max_cpu:.1f}%) "
            f"over the last 30 days. {finding.recommended_target} saves {saving_str}/month.{citation_note}"
        )

    return (
        f"Optimization candidate: {finding.entity_name} ({finding.current_sku_or_type}) flagged under "
        f"{finding.rule_name} for estimated saving of {saving_str}/month.{citation_note}"
    )


def assess_finding_with_rag(
    finding: Finding,
    policy_chunks: list[PolicyChunk],
    provider_name: str | None = None,
    llm_client: Any | None = None,
) -> Finding:
    """Enrich a deterministic Finding with policy-grounded risk level and plain-English reasoning."""
    if provider_name is None:
        provider_name, llm_client = resolve_llm_provider()

    citations = [chunk.citation for chunk in policy_chunks]
    policy_risk, tier, requires_exec = _determine_policy_risk_and_tier(finding, policy_chunks)

    explanation = _offline_explain_finding(finding, policy_risk, citations)
    used_provider = "offline-policy-engine"
    final_risk: RiskLevel = policy_risk

    if llm_client is not None:
        try:
            structured_llm = llm_client.with_structured_output(LLMRiskDecision)
            policy_context = "\n\n".join(c.content for c in policy_chunks)
            prompt = (
                "You are CloudSaver, a conservative Microsoft 365 & Azure FinOps consultant.\n"
                "NEVER change or recalculate savings amounts; accept the exact INR figures provided.\n"
                "Explain the finding clearly in plain English and confirm the risk level using the retrieved policy.\n"
                "If policy mandates Executive/VIP, Legal Hold, or Production protection, risk MUST be HIGH.\n\n"
                f"FINDING:\n"
                f"- Entity: {finding.entity_name} ({finding.entity_id})\n"
                f"- Category: {finding.category} | Rule: {finding.rule_name}\n"
                f"- Dept/Env: {finding.environment_or_dept} | SKU/Type: {finding.current_sku_or_type}\n"
                f"- Recommended Action: {finding.recommended_action}\n"
                f"- Monthly Saving (exact): {format_inr(finding.estimated_monthly_saving_inr)}\n"
                f"- Evidence: {finding.evidence}\n"
                f"- Policy Baseline Risk: {policy_risk}\n\n"
                f"RETRIEVED IT & FINOPS POLICIES:\n{policy_context}\n"
            )
            res: LLMRiskDecision = structured_llm.invoke(prompt)
            # Enforce policy floor: never let LLM downgrade a policy-mandated HIGH risk
            if policy_risk == "HIGH":
                final_risk = "HIGH"
            else:
                final_risk = res.risk_level
            explanation = f"{res.plain_english_explanation} ({res.policy_reason})".strip()
            used_provider = provider_name
        except Exception:
            # Graceful fallback to offline explanation so pipeline never fails on transient API errors
            used_provider = "offline-policy-engine (fallback)"

    return finding.model_copy(
        update={
            "risk_level": final_risk,
            "ai_explanation": explanation,
            "policy_citations": citations,
            "policy_snippets": policy_chunks,
            "approval_tier": tier,
            "requires_executive_signoff": requires_exec,
            "generated_by": used_provider,
        }
    )


def draft_owner_email(
    finding: Finding,
    plan_item: PlanItem,
    provider_name: str | None = None,
    llm_client: Any | None = None,
) -> EmailDraft:
    """Draft a polite, concrete owner email ONLY for an approved remediation item."""
    if provider_name is None:
        provider_name, llm_client = resolve_llm_provider()

    saving_str = format_inr(finding.estimated_monthly_saving_inr)
    annual_str = format_inr(finding.estimated_annual_saving_inr)

    if finding.entity_type == "cloud_resource":
        subject = f"[CloudSaver FinOps Action] Confirm status of {finding.entity_name} ({saving_str}/mo saving)"
        ev = finding.evidence
        metric_line = (
            f"30-day average CPU of {ev.get('avg_cpu_percent', 0):.1f}% (peak {ev.get('max_cpu_percent', 0):.1f}%)"
            if "avg_cpu_percent" in ev
            else f"unattached status for {ev.get('days_idle', 0)} days"
        )
        default_body = (
            f"Hi {plan_item.owner_name},\n\n"
            f"As part of our quarterly Azure FinOps right-sizing review, we noticed that "
            f"{finding.current_sku_or_type} '{finding.entity_name}' in the '{finding.environment_or_dept}' "
            f"environment shows {metric_line}.\n\n"
            f"Proposed Action ({plan_item.wave}): {finding.recommended_action}\n"
            f"Estimated Saving: {saving_str}/month ({annual_str}/year)\n"
            f"Target Review Deadline: {plan_item.deadline}\n\n"
            f"Could you please confirm by {plan_item.deadline} whether this resource is still needed "
            f"(e.g., for DR/failover or upcoming sprints), or reply 'Approved' so CloudOps can proceed safely?\n\n"
            f"Best regards,\nCloudSaver FinOps Operations"
        )
    else:
        subject = f"[CloudSaver M365 Review] Confirm licence action for {finding.entity_name} ({saving_str}/mo saving)"
        ev = finding.evidence
        usage_note = (
            f"status '{ev.get('employment_status')}'"
            if finding.category == "licence_departed"
            else (
                f"no recorded sign-in for {ev.get('days_since_signin')} days"
                if finding.category == "licence_dormant"
                else f"email-only usage ({', '.join(ev.get('apps_used') or ['Outlook'])})"
            )
        )
        default_body = (
            f"Hi {plan_item.owner_name},\n\n"
            f"During our Microsoft 365 licence optimization audit, '{finding.entity_name}' "
            f"({finding.current_sku_or_type}) was flagged due to {usage_note}.\n\n"
            f"Proposed Action ({plan_item.wave}): {finding.recommended_action}\n"
            f"Estimated Saving: {saving_str}/month ({annual_str}/year)\n"
            f"Target Response Deadline: {plan_item.deadline}\n\n"
            f"Please confirm by {plan_item.deadline} if there is any business exception or compliance hold "
            f"requiring this licence to stay unchanged; otherwise IT Ops will execute the approved change.\n\n"
            f"Best regards,\nCloudSaver IT Asset Management"
        )

    final_subject = subject
    final_body = default_body
    used_provider = "offline-policy-engine"

    if llm_client is not None:
        try:
            structured_llm = llm_client.with_structured_output(LLMEmailContent)
            prompt = (
                "Draft a concise, polite business email asking the owner to confirm a proposed IT/Cloud cost action.\n"
                "Keep exact entity names, exact INR saving numbers, and the exact deadline unchanged.\n\n"
                f"Recipient: {plan_item.owner_name} <{plan_item.owner_email}>\n"
                f"Entity: {finding.entity_name} ({finding.current_sku_or_type})\n"
                f"Finding Summary: {finding.ai_explanation}\n"
                f"Proposed Action: {finding.recommended_action}\n"
                f"Saving: {saving_str}/month ({annual_str}/year)\n"
                f"Deadline: {plan_item.deadline}\n"
                f"Wave: {plan_item.wave}\n"
            )
            res: LLMEmailContent = structured_llm.invoke(prompt)
            final_subject = res.subject.strip()
            final_body = res.body.strip()
            used_provider = provider_name
        except Exception:
            used_provider = "offline-policy-engine (fallback)"

    return EmailDraft(
        email_id=f"EML-{finding.finding_id.split('-')[-1]}",
        finding_id=finding.finding_id,
        plan_item_id=plan_item.plan_item_id,
        recipient_name=plan_item.owner_name,
        recipient_email=plan_item.owner_email,
        subject=final_subject,
        body=final_body,
        status="QUEUED_DISPATCHED",
        generated_by=used_provider,
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
