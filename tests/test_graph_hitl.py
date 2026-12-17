"""End-to-end tests for LangGraph HITL interrupt, safety blocks, and SQLite savings ledger."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from cloudsaver.config import get_settings
from cloudsaver.database import SavingsDatabase
from cloudsaver.graph import resume_approval_workflow, start_audit_workflow
from cloudsaver.tools import create_remediation_task_tool, send_owner_email_tool


def test_action_tools_block_unapproved_calls() -> None:
    with pytest.raises(PermissionError):
        send_owner_email_tool.invoke(
            {
                "run_id": "RUN-TEST",
                "finding_id": "FND-001",
                "plan_item_id": "PLN-001",
                "recipient_name": "Owner",
                "recipient_email": "owner@example.com",
                "subject": "Test",
                "body": "Body",
                "approved": False,
            }
        )

    with pytest.raises(PermissionError):
        create_remediation_task_tool.invoke(
            {
                "run_id": "RUN-TEST",
                "finding_id": "FND-001",
                "plan_item_id": "PLN-001",
                "title": "Test",
                "description": "Desc",
                "wave": "Wave 1: Quick Wins",
                "owner_name": "Owner",
                "owner_email": "owner@example.com",
                "priority": "High",
                "deadline": "2026-12-15",
                "estimated_monthly_saving_inr": 1000.0,
                "approved": False,
            }
        )


def test_langgraph_hitl_interrupt_and_selective_resume(tmp_path: Path) -> None:
    db_file = tmp_path / "test_cloudsaver.db"
    data_dir = get_settings().data_dir
    users_df = pd.read_csv(data_dir / "sample_users_licences.csv").head(40)
    cloud_df = pd.read_csv(data_dir / "sample_cloud_resources.csv").head(12)

    graph, thread_cfg, paused_state = start_audit_workflow(
        users_df=users_df,
        cloud_df=cloud_df,
        reference_date="2026-12-08",
        llm_mode_override="offline",
        db_path=str(db_file),
        run_id="RUN-HITL-01",
    )

    # Phase 1 must pause at approval_gate interrupt and persist zero emails/tasks
    assert "__interrupt__" in paused_state
    db = SavingsDatabase(db_file)
    bundle_before = db.load_run_bundle("RUN-HITL-01")
    assert bundle_before is not None
    assert len(bundle_before["plan_items"]) > 0
    assert len(bundle_before["emails"]) == 0
    assert len(bundle_before["tasks"]) == 0

    # Approve ONLY Wave 1 Quick Wins; reject everything else
    decisions = {}
    approved_expected = 0
    for item in bundle_before["plan_items"]:
        if item.wave_number == 1:
            decisions[item.plan_item_id] = {"status": "APPROVED", "note": "Approved quick win"}
            approved_expected += 1
        else:
            decisions[item.plan_item_id] = {"status": "REJECTED", "note": "Hold for later"}

    final_state = resume_approval_workflow(graph, thread_cfg, decisions)
    assert final_state["status"] == "COMPLETED"
    assert len(final_state["emails"]) == approved_expected
    assert len(final_state["tasks"]) == approved_expected

    # Verify ledger updates when tasks are marked COMPLETED
    ledger_before = db.get_savings_ledger("RUN-HITL-01")
    assert ledger_before["planned"] > 0
    assert ledger_before["approved"] > 0
    assert ledger_before["achieved"] == 0.0

    completed_count = db.mark_wave_tasks_completed("RUN-HITL-01", "Wave 1")
    assert completed_count == approved_expected

    ledger_after = db.get_savings_ledger("RUN-HITL-01")
    assert ledger_after["achieved"] == ledger_before["approved"]
