"""SQLite persistence layer for CloudSaver audit runs, plan approvals, emails, and savings tracking."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from cloudsaver.config import get_settings
from cloudsaver.models import (
    ApprovalStatus,
    AuditSummary,
    EmailDraft,
    Finding,
    PlanItem,
    RemediationTask,
    TaskStatus,
)


class SavingsDatabase:
    """Thread-safe lightweight SQLite store for CloudSaver FinOps tracking."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else get_settings().db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS audit_runs (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    reference_date TEXT NOT NULL,
                    users_scanned INTEGER NOT NULL,
                    cloud_resources_scanned INTEGER NOT NULL,
                    total_monthly_spend_inr REAL NOT NULL,
                    total_findings INTEGER NOT NULL,
                    licence_findings_count INTEGER NOT NULL,
                    cloud_findings_count INTEGER NOT NULL,
                    planned_monthly_saving_inr REAL NOT NULL,
                    planned_annual_saving_inr REAL NOT NULL,
                    potential_waste_pct REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'AWAITING_APPROVAL'
                );

                CREATE TABLE IF NOT EXISTS findings (
                    run_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, finding_id),
                    FOREIGN KEY (run_id) REFERENCES audit_runs(run_id)
                );

                CREATE TABLE IF NOT EXISTS plan_items (
                    run_id TEXT NOT NULL,
                    plan_item_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    wave_number INTEGER NOT NULL,
                    priority_rank INTEGER NOT NULL,
                    risk_level TEXT NOT NULL,
                    estimated_monthly_saving_inr REAL NOT NULL,
                    approval_status TEXT NOT NULL DEFAULT 'PENDING',
                    decision_note TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, plan_item_id),
                    FOREIGN KEY (run_id) REFERENCES audit_runs(run_id)
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    run_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    plan_item_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    wave TEXT NOT NULL,
                    owner_name TEXT NOT NULL,
                    owner_email TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    deadline TEXT NOT NULL,
                    estimated_monthly_saving_inr REAL NOT NULL,
                    realized_monthly_saving_inr REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, task_id),
                    FOREIGN KEY (run_id) REFERENCES audit_runs(run_id)
                );

                CREATE TABLE IF NOT EXISTS emails (
                    run_id TEXT NOT NULL,
                    email_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    plan_item_id TEXT NOT NULL,
                    recipient_name TEXT NOT NULL,
                    recipient_email TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL,
                    generated_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, email_id),
                    FOREIGN KEY (run_id) REFERENCES audit_runs(run_id)
                );
                """
            )

    def save_audit_run(
        self,
        summary: AuditSummary,
        findings: list[Finding],
        plan_items: list[PlanItem],
        status: str = "AWAITING_APPROVAL",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO audit_runs (
                    run_id, created_at, reference_date, users_scanned,
                    cloud_resources_scanned, total_monthly_spend_inr,
                    total_findings, licence_findings_count, cloud_findings_count,
                    planned_monthly_saving_inr, planned_annual_saving_inr,
                    potential_waste_pct, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.run_id,
                    summary.created_at,
                    summary.reference_date,
                    summary.total_users_scanned,
                    summary.total_cloud_resources_scanned,
                    summary.total_monthly_spend_inr,
                    summary.total_findings,
                    summary.licence_findings_count,
                    summary.cloud_findings_count,
                    summary.planned_monthly_saving_inr,
                    summary.planned_annual_saving_inr,
                    summary.potential_waste_pct,
                    status,
                ),
            )
            for f in findings:
                conn.execute(
                    "INSERT OR REPLACE INTO findings (run_id, finding_id, payload_json) VALUES (?, ?, ?)",
                    (summary.run_id, f.finding_id, f.model_dump_json()),
                )
            for p in plan_items:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO plan_items (
                        run_id, plan_item_id, finding_id, wave_number,
                        priority_rank, risk_level, estimated_monthly_saving_inr,
                        approval_status, decision_note, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        summary.run_id,
                        p.plan_item_id,
                        p.finding_id,
                        p.wave_number,
                        p.priority_rank,
                        p.risk_level,
                        p.estimated_monthly_saving_inr,
                        p.approval_status,
                        p.decision_note,
                        p.model_dump_json(),
                    ),
                )

    def update_plan_approvals(
        self,
        run_id: str,
        decisions: dict[str, tuple[ApprovalStatus, str]],
        run_status: str = "APPROVED_IN_PROGRESS",
    ) -> None:
        with self._connect() as conn:
            for plan_item_id, (status, note) in decisions.items():
                row = conn.execute(
                    "SELECT payload_json FROM plan_items WHERE run_id = ? AND plan_item_id = ?",
                    (run_id, plan_item_id),
                ).fetchone()
                if row is None:
                    continue
                item = PlanItem.model_validate_json(row["payload_json"])
                updated = item.model_copy(update={"approval_status": status, "decision_note": note})
                conn.execute(
                    """
                    UPDATE plan_items
                    SET approval_status = ?, decision_note = ?, payload_json = ?
                    WHERE run_id = ? AND plan_item_id = ?
                    """,
                    (status, note, updated.model_dump_json(), run_id, plan_item_id),
                )
            conn.execute(
                "UPDATE audit_runs SET status = ? WHERE run_id = ?",
                (run_status, run_id),
            )

    def save_execution_outputs(
        self,
        run_id: str,
        tasks: list[RemediationTask],
        emails: list[EmailDraft],
        run_status: str = "EXECUTED",
    ) -> None:
        with self._connect() as conn:
            for t in tasks:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO tasks (
                        run_id, task_id, finding_id, plan_item_id, title,
                        description, wave, owner_name, owner_email, priority,
                        deadline, estimated_monthly_saving_inr,
                        realized_monthly_saving_inr, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        t.task_id,
                        t.finding_id,
                        t.plan_item_id,
                        t.title,
                        t.description,
                        t.wave,
                        t.owner_name,
                        t.owner_email,
                        t.priority,
                        t.deadline,
                        t.estimated_monthly_saving_inr,
                        t.realized_monthly_saving_inr,
                        t.status,
                        t.created_at,
                    ),
                )
            for e in emails:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO emails (
                        run_id, email_id, finding_id, plan_item_id,
                        recipient_name, recipient_email, subject, body,
                        status, generated_by, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        e.email_id,
                        e.finding_id,
                        e.plan_item_id,
                        e.recipient_name,
                        e.recipient_email,
                        e.subject,
                        e.body,
                        e.status,
                        e.generated_by,
                        e.created_at,
                    ),
                )
            conn.execute(
                "UPDATE audit_runs SET status = ? WHERE run_id = ?",
                (run_status, run_id),
            )

    def update_task_status(
        self,
        run_id: str,
        task_id: str,
        new_status: TaskStatus,
    ) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT estimated_monthly_saving_inr FROM tasks WHERE run_id = ? AND task_id = ?",
                (run_id, task_id),
            ).fetchone()
            if row is None:
                return
            est = float(row["estimated_monthly_saving_inr"])
            realized = est if new_status == "COMPLETED" else 0.0
            conn.execute(
                """
                UPDATE tasks
                SET status = ?, realized_monthly_saving_inr = ?
                WHERE run_id = ? AND task_id = ?
                """,
                (new_status, realized, run_id, task_id),
            )

    def mark_wave_tasks_completed(self, run_id: str, wave_prefix: str | None = None) -> int:
        """Convenience action for tracking realized savings once remediation is verified."""
        with self._connect() as conn:
            if wave_prefix:
                cur = conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'COMPLETED', realized_monthly_saving_inr = estimated_monthly_saving_inr
                    WHERE run_id = ? AND wave LIKE ? AND status != 'CANCELLED'
                    """,
                    (run_id, f"{wave_prefix}%"),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'COMPLETED', realized_monthly_saving_inr = estimated_monthly_saving_inr
                    WHERE run_id = ? AND status != 'CANCELLED'
                    """,
                    (run_id,),
                )
            return cur.rowcount

    def list_audit_runs(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_runs ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def load_run_bundle(self, run_id: str) -> dict | None:
        with self._connect() as conn:
            run_row = conn.execute(
                "SELECT * FROM audit_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if run_row is None:
                return None

            finding_rows = conn.execute(
                "SELECT payload_json FROM findings WHERE run_id = ? ORDER BY finding_id",
                (run_id,),
            ).fetchall()
            findings = [Finding.model_validate_json(r["payload_json"]) for r in finding_rows]

            plan_rows = conn.execute(
                "SELECT payload_json FROM plan_items WHERE run_id = ? ORDER BY priority_rank",
                (run_id,),
            ).fetchall()
            plan_items = [PlanItem.model_validate_json(r["payload_json"]) for r in plan_rows]

            task_rows = conn.execute(
                "SELECT * FROM tasks WHERE run_id = ? ORDER BY task_id",
                (run_id,),
            ).fetchall()
            tasks = [RemediationTask.model_validate(dict(r)) for r in task_rows]

            email_rows = conn.execute(
                "SELECT * FROM emails WHERE run_id = ? ORDER BY email_id",
                (run_id,),
            ).fetchall()
            emails = [EmailDraft.model_validate(dict(r)) for r in email_rows]

            approved_saving = sum(
                p.estimated_monthly_saving_inr for p in plan_items if p.approval_status == "APPROVED"
            )
            achieved_saving = sum(t.realized_monthly_saving_inr for t in tasks)

            summary = AuditSummary(
                run_id=run_row["run_id"],
                created_at=run_row["created_at"],
                reference_date=run_row["reference_date"],
                total_users_scanned=run_row["users_scanned"],
                total_cloud_resources_scanned=run_row["cloud_resources_scanned"],
                total_monthly_spend_inr=run_row["total_monthly_spend_inr"],
                total_findings=run_row["total_findings"],
                licence_findings_count=run_row["licence_findings_count"],
                cloud_findings_count=run_row["cloud_findings_count"],
                planned_monthly_saving_inr=run_row["planned_monthly_saving_inr"],
                planned_annual_saving_inr=run_row["planned_annual_saving_inr"],
                potential_waste_pct=run_row["potential_waste_pct"],
                approved_monthly_saving_inr=round(approved_saving, 2),
                achieved_monthly_saving_inr=round(achieved_saving, 2),
            )

            return {
                "run_status": run_row["status"],
                "summary": summary,
                "findings": findings,
                "plan_items": plan_items,
                "tasks": tasks,
                "emails": emails,
                "saved_at": datetime.now().isoformat(timespec="seconds"),
            }

    def get_savings_ledger(self, run_id: str) -> dict[str, float]:
        with self._connect() as conn:
            run_row = conn.execute(
                "SELECT planned_monthly_saving_inr FROM audit_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run_row is None:
                return {"planned": 0.0, "approved": 0.0, "achieved": 0.0}
            approved_row = conn.execute(
                """
                SELECT COALESCE(SUM(estimated_monthly_saving_inr), 0.0) AS val
                FROM plan_items WHERE run_id = ? AND approval_status = 'APPROVED'
                """,
                (run_id,),
            ).fetchone()
            achieved_row = conn.execute(
                """
                SELECT COALESCE(SUM(realized_monthly_saving_inr), 0.0) AS val
                FROM tasks WHERE run_id = ?
                """,
                (run_id,),
            ).fetchone()
            return {
                "planned": round(float(run_row["planned_monthly_saving_inr"]), 2),
                "approved": round(float(approved_row["val"]), 2),
                "achieved": round(float(achieved_row["val"]), 2),
            }
