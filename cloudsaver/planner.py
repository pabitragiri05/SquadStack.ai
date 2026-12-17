"""Project plan builder that organizes findings into prioritized remediation waves."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from cloudsaver.models import Finding, PlanItem


WAVE_METADATA = {
    "LOW": ("Wave 1: Quick Wins", 1, 3),
    "MEDIUM": ("Wave 2: Optimization & Right-Sizing", 2, 7),
    "HIGH": ("Wave 3: Policy-Gated Review", 3, 14),
}


def build_project_plan(
    findings: list[Finding],
    reference_date: date | str | None = None,
) -> list[PlanItem]:
    """Order findings: Quick Wins (LOW) first, Medium next, High/Policy-Gated last.

    Within each wave, sort by highest estimated monthly saving descending so
    the highest-impact items sit at the top of the queue.
    """
    if reference_date is None:
        ref = date.today()
    elif isinstance(reference_date, str):
        ref = datetime.strptime(reference_date[:10], "%Y-%m-%d").date()
    else:
        ref = reference_date

    risk_order = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
    sorted_findings = sorted(
        findings,
        key=lambda f: (risk_order.get(f.risk_level, 2), -f.estimated_monthly_saving_inr, f.finding_id),
    )

    plan_items: list[PlanItem] = []
    for rank, finding in enumerate(sorted_findings, start=1):
        wave_label, wave_num, sla_days = WAVE_METADATA.get(
            finding.risk_level, ("Wave 2: Optimization & Right-Sizing", 2, 7)
        )
        deadline = (ref + timedelta(days=sla_days)).isoformat()
        plan_items.append(
            PlanItem(
                plan_item_id=f"PLN-{rank:03d}",
                finding_id=finding.finding_id,
                entity_id=finding.entity_id,
                entity_name=finding.entity_name,
                category=finding.category,
                wave=wave_label,  # type: ignore[arg-type]
                wave_number=wave_num,
                priority_rank=rank,
                owner_name=finding.owner_name,
                owner_email=finding.owner_email,
                recommended_action=finding.recommended_action,
                estimated_monthly_saving_inr=finding.estimated_monthly_saving_inr,
                risk_level=finding.risk_level,
                sla_days=sla_days,
                deadline=deadline,
                approval_status="PENDING",
                decision_note="",
            )
        )
    return plan_items
