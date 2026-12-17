"""Tests for the FastAPI web server and HTML/CSS/JS frontend serving."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import web_server


def test_web_frontend_and_api_end_to_end(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CLOUDSAVER_DB_PATH", str(tmp_path / "web_test.db"))
    monkeypatch.setenv("CLOUDSAVER_LLM_MODE", "offline")
    web_server._ACTIVE_WORKFLOWS.clear()

    client = TestClient(web_server.app)

    # 1. Static HTML/CSS/JS served cleanly
    idx = client.get("/")
    assert idx.status_code == 200
    assert "CloudSaver" in idx.text

    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert "display: none !important;" in css.text

    js = client.get("/static/app.js")
    assert js.status_code == 200
    assert js.text.lstrip().startswith("(() => {")

    # 2. Health endpoint
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # 3. Start Phase 1 audit via sample dataset (pauses at LangGraph HITL gate)
    start_resp = client.post(
        "/api/audit/start",
        data={
            "data_mode": "sample",
            "reference_date": "2026-12-08",
            "inactive_days_threshold": "60",
            "low_cpu_percent_threshold": "5.0",
            "force_offline": "true",
        },
    )
    assert start_resp.status_code == 200
    started = start_resp.json()
    run_id = started["run_id"]
    assert started["is_interrupted"] is True
    assert started["in_memory_checkpoint"] is True
    assert started["summary"]["total_findings"] == 34
    assert len(started["emails"]) == 0
    assert len(started["tasks"]) == 0

    # 4. Approve ONLY Wave 1 Quick Wins and resume LangGraph
    decisions = {}
    wave1_count = 0
    for item in started["plan_items"]:
        if item["wave_number"] == 1:
            decisions[item["plan_item_id"]] = {"status": "APPROVED", "note": "Web API Wave 1"}
            wave1_count += 1
        else:
            decisions[item["plan_item_id"]] = {"status": "REJECTED", "note": "Deferred"}

    app_resp = client.post(
        f"/api/audit/{run_id}/approve",
        json={"decisions": decisions, "llm_mode_override": "offline"},
    )
    assert app_resp.status_code == 200
    approved = app_resp.json()
    assert approved["is_interrupted"] is False
    assert len(approved["emails"]) == wave1_count
    assert len(approved["tasks"]) == wave1_count
    assert approved["ledger"]["approved"] > 0
    assert approved["ledger"]["achieved"] == 0.0

    # 5. Complete Wave 1 tasks in SQLite and verify realized savings update
    comp_resp = client.post(
        f"/api/runs/{run_id}/tasks/complete-wave",
        json={"wave_prefix": "Wave 1"},
    )
    assert comp_resp.status_code == 200
    completed = comp_resp.json()
    assert completed["tasks_completed_count"] == wave1_count
    assert completed["ledger"]["achieved"] == completed["ledger"]["approved"]

    # 6. Benchmark & Policy Q&A endpoints
    bm = client.get("/api/benchmark")
    assert bm.status_code == 200
    assert bm.json()["total_rows"] == 30

    qa = client.post(
        "/api/policy/qa",
        json={"question": "Can we delete an unattached production disk without a snapshot?"},
    )
    assert qa.status_code == 200
    assert qa.json()["citations"]

    # 7. Cloud-only mode (no Microsoft 365 users needed)
    cloud_only = client.post(
        "/api/audit/start",
        data={
            "data_mode": "cloud_sample",
            "reference_date": "2026-12-08",
            "inactive_days_threshold": "60",
            "low_cpu_percent_threshold": "5.0",
            "force_offline": "true",
        },
    )
    assert cloud_only.status_code == 200
    co_data = cloud_only.json()
    assert co_data["summary"]["total_users_scanned"] == 0
    assert co_data["summary"]["total_cloud_resources_scanned"] == 30
    assert co_data["summary"]["cloud_findings_count"] == co_data["summary"]["total_findings"]
    assert co_data["summary"]["total_findings"] > 0
