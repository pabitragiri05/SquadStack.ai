"""FastAPI web server exposing CloudSaver's LangGraph, RAG, SQLite, and benchmark APIs
plus the bespoke HTML/CSS/JS FinOps workstation.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, Field

from cloudsaver.config import get_settings, load_pricing_config
from cloudsaver.database import SavingsDatabase
from cloudsaver.evaluator import run_benchmark_evaluation
from cloudsaver.graph import (
    execute_approved_from_db,
    resume_approval_workflow,
    start_audit_workflow,
)
from cloudsaver.llm import resolve_llm_provider
from cloudsaver.models import TaskStatus
from cloudsaver.tools import answer_policy_question

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

app = FastAPI(
    title="CloudSaver FinOps Instrument",
    version="2.0.0",
    description="M365 & Azure FinOps Optimization API backed by pandas, RAG, LangGraph HITL, and SQLite.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Live LangGraph checkpointed workflow sessions keyed by run_id so HITL resume()
# genuinely continues from the MemorySaver interrupt() node when active in memory.
_ACTIVE_WORKFLOWS: dict[str, tuple[Any, dict[str, Any], str]] = {}


class DecisionPayload(BaseModel):
    status: str = "REJECTED"
    note: str = ""


class ApproveRequest(BaseModel):
    decisions: dict[str, DecisionPayload]
    llm_mode_override: str = ""


class TaskStatusRequest(BaseModel):
    status: TaskStatus


class CompleteWaveRequest(BaseModel):
    wave_prefix: str | None = Field(default=None)


class PolicyQARequest(BaseModel):
    question: str


def _serialize_bundle(run_id: str, db: SavingsDatabase) -> dict[str, Any]:
    bundle = db.load_run_bundle(run_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"Audit run '{run_id}' not found.")
    ledger = db.get_savings_ledger(run_id)
    return {
        "run_id": run_id,
        "run_status": bundle["run_status"],
        "is_interrupted": bundle["run_status"] == "AWAITING_APPROVAL",
        "in_memory_checkpoint": run_id in _ACTIVE_WORKFLOWS,
        "summary": bundle["summary"].model_dump(),
        "findings": [f.model_dump() for f in bundle["findings"]],
        "plan_items": [p.model_dump() for p in bundle["plan_items"]],
        "tasks": [t.model_dump() for t in bundle["tasks"]],
        "emails": [e.model_dump() for e in bundle["emails"]],
        "ledger": ledger,
    }


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    settings = get_settings()
    pricing = load_pricing_config()
    provider_detected, _ = resolve_llm_provider()
    return {
        "status": "ok",
        "provider_detected": provider_detected,
        "defaults": {
            "inactive_days_threshold": settings.inactive_days_threshold,
            "low_cpu_percent_threshold": settings.low_cpu_percent_threshold,
            "reference_date": "2026-12-08",
        },
        "disclaimer": pricing["metadata"]["disclaimer"],
        "db_path": str(settings.db_path),
    }


@app.get("/api/runs")
def api_list_runs() -> dict[str, Any]:
    settings = get_settings()
    db = SavingsDatabase(settings.db_path)
    runs = db.list_audit_runs()
    for run in runs:
        run["ledger"] = db.get_savings_ledger(run["run_id"])
    return {"runs": runs}


@app.get("/api/runs/{run_id}")
def api_get_run(run_id: str) -> dict[str, Any]:
    settings = get_settings()
    db = SavingsDatabase(settings.db_path)
    return _serialize_bundle(run_id, db)


@app.post("/api/audit/start")
async def api_start_audit(
    data_mode: str = Form("sample"),
    reference_date: str = Form("2026-12-08"),
    inactive_days_threshold: int = Form(60),
    low_cpu_percent_threshold: float = Form(5.0),
    force_offline: bool = Form(True),
    users_csv: UploadFile | None = File(default=None),
    cloud_csv: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    settings = get_settings()
    if data_mode == "upload":
        if users_csv is None and cloud_csv is None:
            raise HTTPException(
                status_code=400,
                detail="Upload at least one CSV file (Cloud Resources CSV and/or Users CSV).",
            )
        try:
            if users_csv is not None:
                users_bytes = await users_csv.read()
                users_df = pd.read_csv(io.BytesIO(users_bytes))
            else:
                users_df = pd.DataFrame()
            if cloud_csv is not None:
                cloud_bytes = await cloud_csv.read()
                cloud_df = pd.read_csv(io.BytesIO(cloud_bytes))
            else:
                cloud_df = pd.DataFrame()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse uploaded CSVs: {exc}") from exc
    elif data_mode == "cloud_sample":
        users_df = pd.DataFrame()
        cloud_df = pd.read_csv(settings.data_dir / "sample_cloud_resources.csv")
    else:
        users_df = pd.read_csv(settings.data_dir / "sample_users_licences.csv")
        cloud_df = pd.read_csv(settings.data_dir / "sample_cloud_resources.csv")

    llm_mode_override = "offline" if force_offline else "auto"
    cp = MemorySaver()
    try:
        graph, cfg, paused_state = start_audit_workflow(
            users_df=users_df,
            cloud_df=cloud_df,
            reference_date=reference_date,
            inactive_days_threshold=inactive_days_threshold,
            low_cpu_percent_threshold=low_cpu_percent_threshold,
            llm_mode_override=llm_mode_override,
            db_path=str(settings.db_path),
            checkpointer=cp,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Audit workflow failed: {exc}") from exc

    run_id = paused_state["run_id"]
    _ACTIVE_WORKFLOWS[run_id] = (graph, cfg, llm_mode_override)

    db = SavingsDatabase(settings.db_path)
    payload = _serialize_bundle(run_id, db)
    payload["interrupt_payload"] = paused_state.get("__interrupt__", [])
    return payload


@app.post("/api/audit/{run_id}/approve")
def api_approve_audit(run_id: str, body: ApproveRequest) -> dict[str, Any]:
    settings = get_settings()
    db = SavingsDatabase(settings.db_path)
    decisions = {
        pid: {"status": dec.status.upper(), "note": dec.note}
        for pid, dec in body.decisions.items()
    }

    if not any(d["status"] == "APPROVED" for d in decisions.values()):
        raise HTTPException(status_code=400, detail="Select at least one plan item to approve.")

    bundle_before = db.load_run_bundle(run_id)
    if bundle_before is None:
        raise HTTPException(status_code=404, detail=f"Audit run '{run_id}' not found.")

    active = _ACTIVE_WORKFLOWS.get(run_id)
    if active is not None and bundle_before["run_status"] == "AWAITING_APPROVAL":
        graph, cfg, _ = active
        resume_approval_workflow(graph, cfg, decisions)
        _ACTIVE_WORKFLOWS.pop(run_id, None)
    else:
        execute_approved_from_db(
            run_id=run_id,
            decisions=decisions,
            db_path=str(settings.db_path),
            llm_mode_override=body.llm_mode_override,
        )

    return _serialize_bundle(run_id, db)


@app.patch("/api/runs/{run_id}/tasks/{task_id}")
def api_update_task_status(run_id: str, task_id: str, body: TaskStatusRequest) -> dict[str, Any]:
    settings = get_settings()
    db = SavingsDatabase(settings.db_path)
    db.update_task_status(run_id, task_id, body.status)
    return _serialize_bundle(run_id, db)


@app.post("/api/runs/{run_id}/tasks/complete-wave")
def api_complete_wave_tasks(run_id: str, body: CompleteWaveRequest) -> dict[str, Any]:
    settings = get_settings()
    db = SavingsDatabase(settings.db_path)
    updated = db.mark_wave_tasks_completed(run_id, body.wave_prefix)
    payload = _serialize_bundle(run_id, db)
    payload["tasks_completed_count"] = updated
    return payload


@app.get("/api/benchmark")
def api_benchmark() -> dict[str, Any]:
    report = run_benchmark_evaluation()
    return report.model_dump()


@app.post("/api/policy/qa")
def api_policy_qa(body: PolicyQARequest) -> dict[str, Any]:
    q = body.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    result = answer_policy_question(q)
    return {
        "answer": result["answer"],
        "citations": result["citations"],
        "mode": result["mode"],
        "chunks": [c.model_dump() for c in result.get("chunks", [])],
    }


@app.get("/api/templates/{kind}")
def api_download_template(kind: str) -> FileResponse:
    settings = get_settings()
    if kind == "users":
        path = settings.data_dir / "sample_users_licences.csv"
        filename = "sample_users_licences.csv"
    elif kind == "cloud":
        path = settings.data_dir / "sample_cloud_resources.csv"
        filename = "sample_cloud_resources.csv"
    else:
        raise HTTPException(status_code=404, detail="Template must be 'users' or 'cloud'.")
    return FileResponse(path, media_type="text/csv", filename=filename)


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> Response:
    index_path = WEB_DIR / "index.html"
    if not index_path.exists():
        return JSONResponse({"error": "Frontend assets not found in web/"}, status_code=404)
    return FileResponse(index_path)


if __name__ == "__main__":
    import os
    import uvicorn

    port = int(os.getenv("PORT", "8050"))
    uvicorn.run("web_server:app", host="127.0.0.1", port=port, reload=False)
