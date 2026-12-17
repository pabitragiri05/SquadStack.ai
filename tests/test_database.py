"""Tests for SQLite SavingsDatabase persistence and task status updates."""

from __future__ import annotations

from pathlib import Path

from cloudsaver.database import SavingsDatabase
from cloudsaver.models import AuditSummary, EmailDraft, Finding, PlanItem, RemediationTask


def test_sqlite_ledger_and_load_bundle(tmp_path: Path) -> None:
    db = SavingsDatabase(tmp_path / "ledger.db")
    summary = AuditSummary(
        run_id="RUN-DB-01",
        created_at="2026-12-08T12:00:00",
        reference_date="2026-12-08",
        total_users_scanned=10,
        total_cloud_resources_scanned=5,
        total_monthly_spend_inr=50000.0,
        total_findings=1,
        licence_findings_count=1,
        cloud_findings_count=0,
        planned_monthly_saving_inr=2990.0,
        planned_annual_saving_inr=35880.0,
        potential_waste_pct=6.0,
    )
    finding = Finding(
        finding_id="FND-001",
        entity_id="USR-001",
        entity_name="Test User",
        entity_type="user_licence",
        category="licence_departed",
        rule_id="LIC-001",
        rule_name="Departed",
        environment_or_dept="Sales",
        current_sku_or_type="Microsoft 365 E3",
        recommended_action="Revoke",
        recommended_target="Revoke Licence",
        current_monthly_cost_inr=2990.0,
        estimated_monthly_saving_inr=2990.0,
        estimated_annual_saving_inr=35880.0,
        owner_name="Mgr",
        owner_email="mgr@example.com",
        risk_level="LOW",
    )
    plan_item = PlanItem(
        plan_item_id="PLN-001",
        finding_id="FND-001",
        entity_id="USR-001",
        entity_name="Test User",
        category="licence_departed",
        wave="Wave 1: Quick Wins",
        wave_number=1,
        priority_rank=1,
        owner_name="Mgr",
        owner_email="mgr@example.com",
        recommended_action="Revoke",
        estimated_monthly_saving_inr=2990.0,
        risk_level="LOW",
        sla_days=3,
        deadline="2026-12-11",
    )
    db.save_audit_run(summary, [finding], [plan_item])
    db.update_plan_approvals("RUN-DB-01", {"PLN-001": ("APPROVED", "OK")})

    task = RemediationTask(
        task_id="TSK-001",
        finding_id="FND-001",
        plan_item_id="PLN-001",
        title="Revoke E3",
        description="Departed",
        wave="Wave 1: Quick Wins",
        owner_name="Mgr",
        owner_email="mgr@example.com",
        priority="High",
        deadline="2026-12-11",
        estimated_monthly_saving_inr=2990.0,
        realized_monthly_saving_inr=0.0,
        status="OPEN",
        created_at="2026-12-08T12:01:00",
    )
    email = EmailDraft(
        email_id="EML-001",
        finding_id="FND-001",
        plan_item_id="PLN-001",
        recipient_name="Mgr",
        recipient_email="mgr@example.com",
        subject="Confirm",
        body="Body",
        status="QUEUED_DISPATCHED",
        created_at="2026-12-08T12:01:00",
    )
    db.save_execution_outputs("RUN-DB-01", [task], [email])
    db.update_task_status("RUN-DB-01", "TSK-001", "COMPLETED")

    bundle = db.load_run_bundle("RUN-DB-01")
    assert bundle is not None
    assert bundle["summary"].approved_monthly_saving_inr == 2990.0
    assert bundle["summary"].achieved_monthly_saving_inr == 2990.0
    assert len(db.list_audit_runs()) == 1
