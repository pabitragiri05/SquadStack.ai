"""CLI demonstration script showing the full CloudSaver LangGraph analyze -> approve -> act flow."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from cloudsaver.config import format_inr, get_settings
from cloudsaver.database import SavingsDatabase
from cloudsaver.evaluator import run_benchmark_evaluation
from cloudsaver.graph import resume_approval_workflow, start_audit_workflow


def main() -> None:
    settings = get_settings()
    users_df = pd.read_csv(settings.data_dir / "sample_users_licences.csv")
    cloud_df = pd.read_csv(settings.data_dir / "sample_cloud_resources.csv")

    print("=== CloudSaver CLI Demo ===")
    print(f"Scanning {len(users_df)} M365 users and {len(cloud_df)} Azure resources...")

    graph, cfg, paused = start_audit_workflow(
        users_df=users_df,
        cloud_df=cloud_df,
        reference_date="2026-12-08",
        db_path=str(settings.db_path),
    )

    summary = paused["summary"]
    print(
        f"Phase 1 Complete (Paused at LangGraph HITL Gate): "
        f"{summary['total_findings']} wasteful items found | "
        f"Planned saving {format_inr(summary['planned_monthly_saving_inr'])}/month "
        f"({format_inr(summary['planned_annual_saving_inr'])}/year)"
    )

    decisions = {}
    quick_win_count = 0
    for item in paused["plan_items"]:
        if item["wave_number"] == 1:
            decisions[item["plan_item_id"]] = {"status": "APPROVED", "note": "CLI Quick Win approval"}
            quick_win_count += 1
        else:
            decisions[item["plan_item_id"]] = {"status": "REJECTED", "note": "Deferred"}

    print(f"Approving {quick_win_count} Wave 1 Quick Wins and resuming LangGraph...")
    final_state = resume_approval_workflow(graph, cfg, decisions)

    print(
        f"Phase 2 Executed: {len(final_state['emails'])} owner emails queued | "
        f"{len(final_state['tasks'])} tasks logged in SQLite ({settings.db_path})"
    )

    db = SavingsDatabase(settings.db_path)
    db.mark_wave_tasks_completed(final_state["run_id"], "Wave 1")
    ledger = db.get_savings_ledger(final_state["run_id"])
    print(
        f"Savings Ledger -> Planned: {format_inr(ledger['planned'])}/mo | "
        f"Approved: {format_inr(ledger['approved'])}/mo | "
        f"Achieved: {format_inr(ledger['achieved'])}/mo"
    )

    report = run_benchmark_evaluation()
    print(f"30-Row Accuracy Benchmark: {report.headline}")


if __name__ == "__main__":
    main()
