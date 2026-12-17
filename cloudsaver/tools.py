"""LangChain tool definitions for CloudSaver (CSV analysis, RAG policy retrieval, emails, tasks).

Safety Rule: Action tools (``send_owner_email_tool`` and ``create_remediation_task_tool``)
strictly require ``approved=True``; unapproved execution raises PermissionError.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from cloudsaver.analyzer import analyze_dataframes
from cloudsaver.config import format_inr
from cloudsaver.connectors import CSVConnector
from cloudsaver.database import SavingsDatabase
from cloudsaver.llm import resolve_llm_provider
from cloudsaver.models import EmailDraft, RemediationTask
from cloudsaver.rag import PolicyRetriever

_DEFAULT_RETRIEVER: PolicyRetriever | None = None


def _get_retriever() -> PolicyRetriever:
    global _DEFAULT_RETRIEVER
    if _DEFAULT_RETRIEVER is None:
        _DEFAULT_RETRIEVER = PolicyRetriever()
    return _DEFAULT_RETRIEVER


@tool
def analyze_waste_csvs_tool(
    users_csv_path: str,
    cloud_csv_path: str,
    reference_date: str = "",
) -> str:
    """Run the deterministic pandas FinOps analyzer on two CSV files (users/licences & cloud resources).

    Returns JSON summary with exact counts, monthly spend, and waste savings calculated in Python.
    """
    connector = CSVConnector(Path(users_csv_path), Path(cloud_csv_path))
    users_df = connector.load_users_and_licences()
    cloud_df = connector.load_cloud_resources()
    output = analyze_dataframes(
        users_df=users_df,
        cloud_df=cloud_df,
        reference_date=reference_date or None,
    )
    return json.dumps(
        {
            "total_users_scanned": output.total_users_scanned,
            "total_cloud_resources_scanned": output.total_cloud_resources_scanned,
            "total_monthly_spend_inr": output.total_monthly_spend_inr,
            "total_findings": len(output.findings),
            "planned_monthly_saving_inr": output.planned_monthly_saving_inr,
            "planned_annual_saving_inr": output.planned_annual_saving_inr,
            "finding_ids": [f.finding_id for f in output.findings],
        },
        indent=2,
    )


@tool
def retrieve_it_policy_tool(query: str, top_k: int = 3) -> str:
    """Retrieve relevant IT governance, Cloud FinOps, and approval escalation policy chunks via RAG."""
    retriever = _get_retriever()
    chunks = retriever.retrieve(query=query, top_k=top_k)
    if not chunks:
        return "No matching policy documents found."
    formatted = []
    for c in chunks:
        formatted.append(f"[{c.citation} | score={c.score}]\n{c.content}")
    return "\n\n---\n\n".join(formatted)


@tool
def send_owner_email_tool(
    run_id: str,
    finding_id: str,
    plan_item_id: str,
    recipient_name: str,
    recipient_email: str,
    subject: str,
    body: str,
    approved: bool = False,
    db_path: str = "",
) -> str:
    """Queue and record an owner confirmation email in the outbox ONLY after human approval."""
    if not approved:
        raise PermissionError(
            f"Safety block: Cannot send email for {finding_id} without explicit human approval."
        )

    draft = EmailDraft(
        email_id=f"EML-{finding_id.split('-')[-1]}",
        finding_id=finding_id,
        plan_item_id=plan_item_id,
        recipient_name=recipient_name,
        recipient_email=recipient_email,
        subject=subject,
        body=body,
        status="QUEUED_DISPATCHED",
        generated_by="tool-call",
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    if db_path:
        db = SavingsDatabase(db_path)
        db.save_execution_outputs(run_id=run_id, tasks=[], emails=[draft], run_status="EXECUTED")

    return json.dumps(
        {
            "email_id": draft.email_id,
            "recipient_email": draft.recipient_email,
            "status": draft.status,
            "subject": draft.subject,
        }
    )


@tool
def create_remediation_task_tool(
    run_id: str,
    finding_id: str,
    plan_item_id: str,
    title: str,
    description: str,
    wave: str,
    owner_name: str,
    owner_email: str,
    priority: str,
    deadline: str,
    estimated_monthly_saving_inr: float,
    approved: bool = False,
    db_path: str = "",
) -> str:
    """Create a remediation task in the SQLite tracker ONLY after human approval."""
    if not approved:
        raise PermissionError(
            f"Safety block: Cannot create remediation task for {finding_id} without explicit human approval."
        )

    normalized_priority = priority if priority in {"High", "Medium", "Low"} else "Medium"
    task = RemediationTask(
        task_id=f"TSK-{finding_id.split('-')[-1]}",
        finding_id=finding_id,
        plan_item_id=plan_item_id,
        title=title,
        description=description,
        wave=wave,
        owner_name=owner_name,
        owner_email=owner_email,
        priority=normalized_priority,  # type: ignore[arg-type]
        deadline=deadline,
        estimated_monthly_saving_inr=round(float(estimated_monthly_saving_inr), 2),
        realized_monthly_saving_inr=0.0,
        status="OPEN",
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    if db_path:
        db = SavingsDatabase(db_path)
        db.save_execution_outputs(run_id=run_id, tasks=[task], emails=[], run_status="EXECUTED")

    return json.dumps(
        {
            "task_id": task.task_id,
            "title": task.title,
            "saving": format_inr(task.estimated_monthly_saving_inr),
            "status": task.status,
        }
    )


def get_registered_tools() -> list[Any]:
    """Return the full list of LangChain tools exposed by CloudSaver."""
    return [
        analyze_waste_csvs_tool,
        retrieve_it_policy_tool,
        send_owner_email_tool,
        create_remediation_task_tool,
    ]


def _extract_message_text(content: Any) -> str:
    """Normalize LangChain AIMessage.content (str or list of content blocks) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(p for p in parts if p).strip()
    return str(content)


def answer_policy_question(question: str, retriever: PolicyRetriever | None = None) -> dict[str, Any]:
    """Answer an IT/FinOps policy question using tool-calling (if LLM available) or RAG directly."""
    rag = retriever or _get_retriever()
    chunks = rag.retrieve(question, top_k=3)
    provider_name, llm_client = resolve_llm_provider()

    if llm_client is not None:
        try:
            llm_with_tools = llm_client.bind_tools([retrieve_it_policy_tool])
            first_resp = llm_with_tools.invoke(
                "You are CloudSaver's IT Policy Advisor. Use `retrieve_it_policy_tool` to look up "
                "relevant client governance/FinOps policies before answering concisely.\n\n"
                f"Question: {question}"
            )
            tool_calls = getattr(first_resp, "tool_calls", None) or []
            if tool_calls:
                tool_outputs = []
                for tc in tool_calls:
                    args = tc.get("args", {})
                    q_arg = args.get("query", question)
                    top_k_arg = int(args.get("top_k", 3))
                    tool_outputs.append(retrieve_it_policy_tool.invoke({"query": q_arg, "top_k": top_k_arg}))
                context = "\n\n".join(tool_outputs)
                final_resp = llm_client.invoke(
                    f"Answer the user's question concisely using ONLY these retrieved policy excerpts.\n\n"
                    f"Policies:\n{context}\n\nQuestion: {question}"
                )
                return {
                    "answer": _extract_message_text(final_resp.content),
                    "citations": [c.citation for c in chunks],
                    "chunks": chunks,
                    "mode": f"{provider_name} (tool-calling)",
                }
        except Exception:
            pass

    if not chunks:
        return {
            "answer": "No policy rules matched your query in `knowledge_base/`.",
            "citations": [],
            "chunks": [],
            "mode": "offline-rag",
        }

    top = chunks[0]
    answer_lines = [
        f"Based on **{top.citation}**:",
        "",
        top.content,
    ]
    if len(chunks) > 1:
        answer_lines.extend(["", f"Also relevant: **{chunks[1].citation}**."])
    return {
        "answer": "\n".join(answer_lines),
        "citations": [c.citation for c in chunks],
        "chunks": chunks,
        "mode": "offline-rag",
    }
