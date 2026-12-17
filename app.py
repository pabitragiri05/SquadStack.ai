"""CloudSaver — Interactive Streamlit + Plotly FinOps & Licensing Optimization Dashboard."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from langgraph.checkpoint.memory import MemorySaver

from cloudsaver.config import format_inr, get_settings, load_pricing_config
from cloudsaver.database import SavingsDatabase
from cloudsaver.evaluator import run_benchmark_evaluation
from cloudsaver.graph import (
    execute_approved_from_db,
    resume_approval_workflow,
    start_audit_workflow,
)
from cloudsaver.llm import resolve_llm_provider
from cloudsaver.models import AuditSummary, EmailDraft, Finding, PlanItem, RemediationTask
from cloudsaver.tools import answer_policy_question

st.set_page_config(
    page_title="CloudSaver — M365 & Azure FinOps Agent",
    page_icon="☁️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Subtle clean styling for metric cards & badges
st.markdown(
    """
    <style>
    .risk-badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
    }
    .risk-LOW { background-color: #dcfce7; color: #166534; }
    .risk-MEDIUM { background-color: #fef3c7; color: #92400e; }
    .risk-HIGH { background-color: #fee2e2; color: #991b1b; }
    .hero-box {
        padding: 1rem 1.25rem;
        border-radius: 0.75rem;
        background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
        color: #f8fafc;
        margin-bottom: 1rem;
    }
    .hero-sub { color: #cbd5e1; font-size: 0.92rem; margin-top: 0.2rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


CATEGORY_LABELS = {
    "licence_departed": "Departed Staff Licences",
    "licence_dormant": "Dormant Licences (60d+)",
    "licence_overlicensed": "Over-Licensed (Email-Only)",
    "cloud_idle_vm": "Idle Cloud VMs (<5% CPU)",
    "cloud_orphaned_disk": "Orphaned Managed Disks",
    "cloud_unattached_ip": "Unattached Public IPs",
    "cloud_idle_app_service": "Idle App Services",
}


def _init_session_state() -> None:
    defaults: dict[str, Any] = {
        "checkpointer": MemorySaver(),
        "active_run_id": None,
        "graph_obj": None,
        "thread_config": None,
        "is_interrupted": False,
        "findings": [],
        "plan_items": [],
        "emails": [],
        "tasks": [],
        "summary": None,
        "run_status": None,
        "benchmark_report": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _sync_from_db(run_id: str, db: SavingsDatabase) -> None:
    bundle = db.load_run_bundle(run_id)
    if bundle is None:
        return
    st.session_state["active_run_id"] = run_id
    st.session_state["summary"] = bundle["summary"]
    st.session_state["findings"] = bundle["findings"]
    st.session_state["plan_items"] = bundle["plan_items"]
    st.session_state["tasks"] = bundle["tasks"]
    st.session_state["emails"] = bundle["emails"]
    st.session_state["run_status"] = bundle["run_status"]
    st.session_state["is_interrupted"] = bundle["run_status"] == "AWAITING_APPROVAL"


def _apply_graph_state(state: dict[str, Any], interrupted: bool) -> None:
    st.session_state["active_run_id"] = state.get("run_id") or (state.get("summary") or {}).get("run_id")
    st.session_state["is_interrupted"] = interrupted
    st.session_state["run_status"] = "AWAITING_APPROVAL" if interrupted else state.get("status", "COMPLETED")
    if state.get("summary"):
        st.session_state["summary"] = AuditSummary.model_validate(state["summary"])
    st.session_state["findings"] = [Finding.model_validate(f) for f in state.get("findings", [])]
    st.session_state["plan_items"] = [PlanItem.model_validate(p) for p in state.get("plan_items", [])]
    st.session_state["emails"] = [EmailDraft.model_validate(e) for e in state.get("emails", [])]
    st.session_state["tasks"] = [RemediationTask.model_validate(t) for t in state.get("tasks", [])]


def main() -> None:
    _init_session_state()
    settings = get_settings()
    pricing = load_pricing_config()
    db = SavingsDatabase(settings.db_path)

    st.markdown(
        """
        <div class="hero-box">
            <h2 style="margin:0;">☁️ CloudSaver — Microsoft 365 & Azure FinOps Optimization Agent</h2>
            <div class="hero-sub">
                Deterministic pandas savings math • Policy-grounded RAG risk review •
                LangGraph Human-in-the-Loop approval • SQLite realized savings tracker
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # --- Sidebar Controls ---
    with st.sidebar:
        st.header("⚙️ Audit Controls")

        data_mode = st.radio(
            "Data Source",
            ["Sample Dataset (200 Users + 30 Azure Resources)", "Upload Two CSV Files"],
            index=0,
        )

        uploaded_users = None
        uploaded_cloud = None
        if data_mode == "Upload Two CSV Files":
            uploaded_users = st.file_uploader("1. Users & M365 Licences CSV", type=["csv"])
            uploaded_cloud = st.file_uploader("2. Cloud Resources CSV", type=["csv"])
            with st.expander("Download CSV Templates"):
                sample_u = (settings.data_dir / "sample_users_licences.csv").read_bytes()
                sample_c = (settings.data_dir / "sample_cloud_resources.csv").read_bytes()
                st.download_button("Sample Users CSV", sample_u, "sample_users_licences.csv", "text/csv")
                st.download_button("Sample Cloud CSV", sample_c, "sample_cloud_resources.csv", "text/csv")

        st.subheader("Detection Rules")
        inactive_days = st.slider("Inactive sign-in threshold (days)", 30, 120, 60, step=5)
        low_cpu_pct = st.slider("Low CPU threshold (%)", 1.0, 15.0, 5.0, step=0.5)
        ref_date_val = st.date_input("Audit reference date", value=date(2026, 12, 8))

        provider_detected, _ = resolve_llm_provider()
        use_offline = st.checkbox(
            "Force Offline Policy Engine (fast, zero-API demo)",
            value=(provider_detected == "offline-policy-engine"),
        )
        llm_mode_str = "offline" if use_offline else "auto"
        st.caption(
            f"AI Engine: `{ 'offline-policy-engine' if use_offline else provider_detected }` "
            "(pandas always owns 100% of numbers)"
        )

        analyze_clicked = st.button("🔍 Analyze Spend & Build Plan", type="primary", width="stretch")

        st.divider()
        st.subheader("🔌 Azure-Ready Connectors")
        st.info(
            "**Active:** `CSVConnector`\n\n"
            "**Production Ready:** `MicrosoftGraphConnector` & `AzureCostManagementConnector` "
            "share the exact DataFrame contract in `cloudsaver/connectors.py`."
        )

        past_runs = db.list_audit_runs()
        if past_runs:
            st.divider()
            st.subheader("🗄️ Saved Runs (SQLite)")
            run_labels = {
                f"{r['run_id']} ({r['total_findings']} items | {format_inr(r['planned_monthly_saving_inr'])}/mo)": r["run_id"]
                for r in past_runs[:10]
            }
            selected_label = st.selectbox("Load previous run", list(run_labels.keys()))
            if st.button("Load Selected Run", width="stretch"):
                _sync_from_db(run_labels[selected_label], db)
                st.session_state["graph_obj"] = None
                st.session_state["thread_config"] = None
                st.rerun()

        st.divider()
        st.caption(pricing["metadata"]["disclaimer"])

    # --- Trigger Phase 1 Analysis ---
    if analyze_clicked:
        try:
            if data_mode.startswith("Sample"):
                users_df = pd.read_csv(settings.data_dir / "sample_users_licences.csv")
                cloud_df = pd.read_csv(settings.data_dir / "sample_cloud_resources.csv")
            else:
                if uploaded_users is None or uploaded_cloud is None:
                    st.error("Please upload both CSV files before clicking Analyze.")
                    st.stop()
                users_df = pd.read_csv(uploaded_users)
                cloud_df = pd.read_csv(uploaded_cloud)

            with st.spinner("Running pandas waste rules -> RAG policy retrieval -> LangGraph planning..."):
                cp = MemorySaver()
                graph, cfg, paused_state = start_audit_workflow(
                    users_df=users_df,
                    cloud_df=cloud_df,
                    reference_date=ref_date_val.isoformat(),
                    inactive_days_threshold=inactive_days,
                    low_cpu_percent_threshold=low_cpu_pct,
                    llm_mode_override=llm_mode_str,
                    db_path=str(settings.db_path),
                    checkpointer=cp,
                )
                st.session_state["checkpointer"] = cp
                st.session_state["graph_obj"] = graph
                st.session_state["thread_config"] = cfg
                _apply_graph_state(paused_state, interrupted=("__interrupt__" in paused_state))
            st.success("Analysis complete! LangGraph paused at the Human Approval Gate.")
        except Exception as exc:
            st.error(f"Analysis failed: {exc}")

    summary: AuditSummary | None = st.session_state.get("summary")
    findings: list[Finding] = st.session_state.get("findings", [])
    plan_items: list[PlanItem] = st.session_state.get("plan_items", [])
    emails: list[EmailDraft] = st.session_state.get("emails", [])
    tasks: list[RemediationTask] = st.session_state.get("tasks", [])
    active_run_id: str | None = st.session_state.get("active_run_id")

    # Refresh ledger from SQLite if run exists
    ledger = (
        db.get_savings_ledger(active_run_id)
        if active_run_id
        else {"planned": 0.0, "approved": 0.0, "achieved": 0.0}
    )

    if summary is not None:
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric(
            "Total Monthly Spend",
            format_inr(summary.total_monthly_spend_inr),
            f"{summary.total_users_scanned} users | {summary.total_cloud_resources_scanned} cloud",
        )
        c2.metric(
            "Wasteful Items Found",
            f"{summary.total_findings} items",
            f"{summary.potential_waste_pct:.1f}% of monthly spend",
        )
        c3.metric(
            "Planned Saving",
            f"{format_inr(ledger['planned'])}/mo",
            f"{format_inr(ledger['planned'] * 12)}/yr potential",
        )
        c4.metric(
            "Approved Saving",
            f"{format_inr(ledger['approved'])}/mo",
            f"{sum(1 for p in plan_items if p.approval_status == 'APPROVED')} of {len(plan_items)} approved",
        )
        c5.metric(
            "Achieved So Far",
            f"{format_inr(ledger['achieved'])}/mo",
            f"{sum(1 for t in tasks if t.status == 'COMPLETED')} tasks completed",
        )
    else:
        st.info(
            "Click **Analyze Spend & Build Plan** in the left sidebar to scan the 200 sample users and 30 Azure resources "
            "(or upload your own CSVs). You can also jump to **Tab 5** anytime to run the 30-row accuracy benchmark."
        )

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "📊 Overview & Savings Dashboard",
            "🔎 Findings & RAG Policy Review",
            "🛡️ Project Plan & Approval Gate",
            "✉️ Owner Emails & Savings Tracker",
            "🎯 30-Row Accuracy & Policy Q&A",
        ]
    )

    # --- TAB 1: Overview & Plotly Dashboard ---
    with tab1:
        if summary is None or not findings:
            st.write("Run an analysis in the sidebar to populate the FinOps dashboard.")
        else:
            col_left, col_right = st.columns(2)

            with col_left:
                funnel_df = pd.DataFrame(
                    {
                        "Stage": [
                            "1. Planned Waste Saving",
                            "2. Human Approved",
                            "3. Actions Executed (Emails/Tasks)",
                            "4. Achieved Saving So Far",
                        ],
                        "Monthly Saving (INR)": [
                            ledger["planned"],
                            ledger["approved"],
                            sum(t.estimated_monthly_saving_inr for t in tasks),
                            ledger["achieved"],
                        ],
                    }
                )
                fig_funnel = px.bar(
                    funnel_df,
                    x="Monthly Saving (INR)",
                    y="Stage",
                    orientation="h",
                    text=funnel_df["Monthly Saving (INR)"].apply(format_inr),
                    title="Monthly Savings Pipeline (Planned vs. Achieved)",
                    color="Stage",
                    color_discrete_sequence=["#3b82f6", "#6366f1", "#f59e0b", "#10b981"],
                )
                fig_funnel.update_layout(showlegend=False, yaxis={"categoryorder": "array", "categoryarray": funnel_df["Stage"][::-1].tolist()})
                fig_funnel.update_traces(textposition="outside")
                st.plotly_chart(fig_funnel, width="stretch")

            with col_right:
                cat_rows = [
                    {
                        "Category": CATEGORY_LABELS.get(f.category, f.category),
                        "Monthly Saving (INR)": f.estimated_monthly_saving_inr,
                        "Entity Type": "M365 Licences" if f.entity_type == "user_licence" else "Azure Cloud",
                    }
                    for f in findings
                ]
                cat_df = (
                    pd.DataFrame(cat_rows)
                    .groupby(["Category", "Entity Type"], as_index=False)["Monthly Saving (INR)"]
                    .sum()
                    .sort_values("Monthly Saving (INR)", ascending=True)
                )
                fig_cat = px.bar(
                    cat_df,
                    x="Monthly Saving (INR)",
                    y="Category",
                    color="Entity Type",
                    orientation="h",
                    text=cat_df["Monthly Saving (INR)"].apply(format_inr),
                    title="Monthly Waste Breakdown by Rule Category",
                    color_discrete_map={"M365 Licences": "#2563eb", "Azure Cloud": "#0d9488"},
                )
                fig_cat.update_traces(textposition="outside")
                st.plotly_chart(fig_cat, width="stretch")

            col_b1, col_b2 = st.columns(2)
            with col_b1:
                wave_df = pd.DataFrame(
                    [
                        {
                            "Wave": p.wave,
                            "Risk": p.risk_level,
                            "Monthly Saving (INR)": p.estimated_monthly_saving_inr,
                            "Items": 1,
                        }
                        for p in plan_items
                    ]
                )
                wave_agg = wave_df.groupby(["Wave", "Risk"], as_index=False).agg(
                    Monthly_Saving=("Monthly Saving (INR)", "sum"),
                    Count=("Items", "sum"),
                )
                fig_wave = px.bar(
                    wave_agg,
                    x="Wave",
                    y="Monthly_Saving",
                    color="Risk",
                    text=wave_agg.apply(
                        lambda r: f"{int(r['Count'])} items ({format_inr(r['Monthly_Saving'])})", axis=1
                    ),
                    title="3-Wave Execution Plan (Quick Wins First, Policy-Gated Last)",
                    color_discrete_map={"LOW": "#16a34a", "MEDIUM": "#d97706", "HIGH": "#dc2626"},
                )
                fig_wave.update_traces(textposition="outside")
                st.plotly_chart(fig_wave, width="stretch")

            with col_b2:
                dept_df = (
                    pd.DataFrame(
                        [
                            {
                                "Dept / Env": f.environment_or_dept,
                                "Monthly Saving (INR)": f.estimated_monthly_saving_inr,
                            }
                            for f in findings
                        ]
                    )
                    .groupby("Dept / Env", as_index=False)["Monthly Saving (INR)"]
                    .sum()
                    .sort_values("Monthly Saving (INR)", ascending=False)
                )
                fig_dept = px.pie(
                    dept_df,
                    names="Dept / Env",
                    values="Monthly Saving (INR)",
                    hole=0.45,
                    title="Savings Potential by Department / Azure Environment",
                )
                st.plotly_chart(fig_dept, width="stretch")

    # --- TAB 2: Findings & RAG Policy Review ---
    with tab2:
        if not findings:
            st.write("No findings loaded yet.")
        else:
            f_col1, f_col2, f_col3 = st.columns([1, 1, 2])
            risk_filter = f_col1.multiselect("Risk Level", ["LOW", "MEDIUM", "HIGH"], default=["LOW", "MEDIUM", "HIGH"])
            type_filter = f_col2.multiselect("Domain", ["user_licence", "cloud_resource"], default=["user_licence", "cloud_resource"])
            search_q = f_col3.text_input("Search entity, title, SKU, or rule", placeholder="e.g., CEO, vm-prod, Departed")

            filtered = [
                f
                for f in findings
                if f.risk_level in risk_filter
                and f.entity_type in type_filter
                and (
                    not search_q.strip()
                    or search_q.lower() in f.entity_name.lower()
                    or search_q.lower() in f.ai_explanation.lower()
                    or search_q.lower() in f.current_sku_or_type.lower()
                    or search_q.lower() in str(f.evidence).lower()
                )
            ]

            st.caption(f"Showing {len(filtered)} of {len(findings)} findings")

            table_df = pd.DataFrame(
                [
                    {
                        "ID": f.finding_id,
                        "Entity": f.entity_name,
                        "Type": "M365 Licence" if f.entity_type == "user_licence" else "Azure Resource",
                        "Dept / Env": f.environment_or_dept,
                        "SKU / Tier": f.current_sku_or_type,
                        "Risk": f.risk_level,
                        "Monthly Saving": format_inr(f.estimated_monthly_saving_inr),
                        "Recommended Action": f.recommended_target,
                        "Owner": f.owner_name,
                    }
                    for f in filtered
                ]
            )
            st.dataframe(table_df, width="stretch", hide_index=True)

            if filtered:
                st.subheader("Inspect Finding Detail + RAG Policy Grounding")
                options = {
                    f"{f.finding_id} — {f.entity_name} [{f.risk_level}] ({format_inr(f.estimated_monthly_saving_inr)}/mo)": f
                    for f in filtered
                }
                chosen_label = st.selectbox("Select finding to inspect", list(options.keys()))
                chosen = options[chosen_label]

                d1, d2 = st.columns([3, 2])
                with d1:
                    st.markdown(
                        f"**{chosen.entity_name}** (`{chosen.entity_id}`) &nbsp; "
                        f"<span class='risk-badge risk-{chosen.risk_level}'>{chosen.risk_level} RISK</span>",
                        unsafe_allow_html=True,
                    )
                    st.write(f"**Rule:** `{chosen.rule_id}` — {chosen.rule_name}")
                    st.write(f"**AI Explanation ({chosen.generated_by}):** {chosen.ai_explanation}")
                    st.write(
                        f"**Deterministic Math (pandas):** Current `{format_inr(chosen.current_monthly_cost_inr)}/mo` → "
                        f"Estimated Saving `{format_inr(chosen.estimated_monthly_saving_inr)}/mo` "
                        f"(`{format_inr(chosen.estimated_annual_saving_inr)}/yr`)"
                    )
                    st.write(f"**Approval Tier:** {chosen.approval_tier}")
                    st.json(chosen.evidence)

                with d2:
                    st.markdown("**Retrieved Client Policy Snippets (RAG)**")
                    if not chosen.policy_snippets:
                        st.caption("No policy chunks attached.")
                    for chunk in chosen.policy_snippets:
                        with st.expander(f"📜 {chunk.citation} (score {chunk.score:.2f})", expanded=True):
                            st.markdown(chunk.content)

    # --- TAB 3: Project Plan & Human Approval Gate ---
    with tab3:
        if not plan_items:
            st.write("Run an analysis first to generate the 3-Wave remediation project plan.")
        else:
            if st.session_state.get("is_interrupted"):
                st.warning(
                    "⏸️ **LangGraph Workflow Paused at Human Approval Gate (`interrupt`)**: "
                    "Nothing has been modified or sent yet. Review the prioritized plan below, "
                    "select the items you approve, and click **Execute Approved Actions**."
                )
            else:
                st.success(f"Workflow status: `{st.session_state.get('run_status')}`")

            b1, b2, b3 = st.columns(3)
            if b1.button("✅ Pre-Select Wave 1 Quick Wins Only", width="stretch"):
                st.session_state["approval_preset"] = "wave1"
            if b2.button("✅ Pre-Select Wave 1 + Wave 2", width="stretch"):
                st.session_state["approval_preset"] = "wave1_2"
            if b3.button("⬜ Clear All Selections", width="stretch"):
                st.session_state["approval_preset"] = "none"

            preset = st.session_state.get("approval_preset")
            plan_rows = []
            for p in plan_items:
                if preset == "wave1":
                    checked = p.wave_number == 1
                elif preset == "wave1_2":
                    checked = p.wave_number in (1, 2)
                elif preset == "none":
                    checked = False
                else:
                    checked = p.approval_status == "APPROVED"

                plan_rows.append(
                    {
                        "Approve": checked,
                        "Rank": p.priority_rank,
                        "Plan ID": p.plan_item_id,
                        "Wave": p.wave,
                        "Risk": p.risk_level,
                        "Entity": p.entity_name,
                        "Action": p.recommended_action,
                        "Saving (INR/mo)": p.estimated_monthly_saving_inr,
                        "Owner": p.owner_name,
                        "Deadline": p.deadline,
                        "Decision Note": p.decision_note,
                    }
                )

            edited_df = st.data_editor(
                pd.DataFrame(plan_rows),
                width="stretch",
                hide_index=True,
                disabled=["Rank", "Plan ID", "Wave", "Risk", "Entity", "Action", "Saving (INR/mo)", "Owner", "Deadline"],
                column_config={
                    "Approve": st.column_config.CheckboxColumn("Approve?", default=False),
                    "Saving (INR/mo)": st.column_config.NumberColumn(format="₹%.0f"),
                },
            )

            approved_count = int(edited_df["Approve"].sum())
            approved_sum = float(edited_df.loc[edited_df["Approve"], "Saving (INR/mo)"].sum())
            st.write(
                f"**Selected for execution:** {approved_count} of {len(edited_df)} items "
                f"(**{format_inr(approved_sum)}/month**)"
            )

            execute_clicked = st.button(
                "🚀 Approve Selected & Execute Actions (Draft Emails + Create Tasks)",
                type="primary",
                disabled=(approved_count == 0),
            )

            if execute_clicked and active_run_id:
                decisions = {}
                for _, row in edited_df.iterrows():
                    pid = str(row["Plan ID"])
                    decisions[pid] = {
                        "status": "APPROVED" if bool(row["Approve"]) else "REJECTED",
                        "note": str(row.get("Decision Note") or ""),
                    }

                with st.spinner("Resuming LangGraph workflow -> Drafting owner emails -> Creating SQLite tasks..."):
                    graph_obj = st.session_state.get("graph_obj")
                    thread_cfg = st.session_state.get("thread_config")
                    if graph_obj is not None and thread_cfg is not None and st.session_state.get("is_interrupted"):
                        final_state = resume_approval_workflow(graph_obj, thread_cfg, decisions)
                    else:
                        final_state = execute_approved_from_db(
                            run_id=active_run_id,
                            decisions=decisions,
                            db_path=str(settings.db_path),
                            llm_mode_override=llm_mode_str,
                        )
                    _apply_graph_state(final_state, interrupted=False)
                    st.session_state.pop("approval_preset", None)
                st.success(
                    f"Executed {len(st.session_state['emails'])} approved items! "
                    "Inspect the generated owner emails & tasks in Tab 4."
                )
                st.rerun()

    # --- TAB 4: Owner Emails, Tasks & Realized Savings Tracker ---
    with tab4:
        if not emails and not tasks:
            st.info(
                "No emails or tasks have been created yet. Approve items in **Tab 3** to trigger action execution."
            )
        else:
            st.subheader("✉️ Owner Confirmation Emails (Approval-Gated Outbox)")
            for em in emails:
                with st.expander(f"📧 {em.email_id} → {em.recipient_name} <{em.recipient_email}> | {em.subject}"):
                    st.caption(f"Status: `{em.status}` | Generated by: `{em.generated_by}` | Plan Item: `{em.plan_item_id}`")
                    st.text(em.body)

            st.divider()
            st.subheader("✅ Remediation Tasks & Realized Savings Tracker (SQLite)")

            t_col1, t_col2 = st.columns([1, 3])
            if t_col1.button("🏆 Mark Wave 1 Tasks Completed", width="stretch") and active_run_id:
                db.mark_wave_tasks_completed(active_run_id, "Wave 1")
                _sync_from_db(active_run_id, db)
                st.rerun()
            if t_col2.button("✅ Mark All Approved Tasks Completed", width="content") and active_run_id:
                db.mark_wave_tasks_completed(active_run_id, None)
                _sync_from_db(active_run_id, db)
                st.rerun()

            tasks_df = pd.DataFrame(
                [
                    {
                        "Task ID": t.task_id,
                        "Title": t.title,
                        "Wave": t.wave,
                        "Owner": t.owner_name,
                        "Deadline": t.deadline,
                        "Est. Saving": format_inr(t.estimated_monthly_saving_inr),
                        "Realized Saving": format_inr(t.realized_monthly_saving_inr),
                        "Status": t.status,
                    }
                    for t in tasks
                ]
            )
            st.dataframe(tasks_df, width="stretch", hide_index=True)

            if active_run_id and tasks:
                st.markdown("**Update Individual Task Status**")
                u1, u2, u3 = st.columns([2, 1, 1])
                task_pick = u1.selectbox("Task", [f"{t.task_id} — {t.title}" for t in tasks])
                new_status = u2.selectbox("Status", ["OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED"])
                if u3.button("Update Task", width="stretch"):
                    tid = task_pick.split(" — ")[0]
                    db.update_task_status(active_run_id, tid, new_status)  # type: ignore[arg-type]
                    _sync_from_db(active_run_id, db)
                    st.rerun()

    # --- TAB 5: 30-Row Accuracy Benchmark & Policy Q&A ---
    with tab5:
        st.subheader("🎯 30-Row Ground-Truth Accuracy Benchmark")
        st.write(
            "Validates CloudSaver against 30 manually labeled ground-truth rows "
            "(18 M365 users + 12 Azure resources, including edge cases like Parental Leave, "
            "Service Accounts, Burst Batch VMs, CEO's Assistant, Legal Hold, and Quarterly Auditors)."
        )

        if st.button("▶️ Run 30-Row Accuracy Test Now", type="primary") or st.session_state["benchmark_report"] is None:
            st.session_state["benchmark_report"] = run_benchmark_evaluation()

        report = st.session_state["benchmark_report"]
        if report is not None:
            st.success(f"**Result:** {report.headline}")

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Caught (TP)", f"{report.true_positives} / {report.expected_waste_count}")
            m2.metric("Wrongly Flagged (FP)", f"{report.false_positives}")
            m3.metric("Recall", f"{report.recall * 100:.1f}%")
            m4.metric("Precision", f"{report.precision * 100:.1f}%")
            m5.metric("Risk Match on TP", f"{report.risk_accuracy_on_tp * 100:.1f}%")

            cm_col, detail_col = st.columns([1, 2])
            with cm_col:
                z = [[report.true_positives, report.false_negatives], [report.false_positives, report.true_negatives]]
                fig_cm = go.Figure(
                    data=go.Heatmap(
                        z=z,
                        x=["Predicted Waste", "Predicted Healthy"],
                        y=["Actual Waste", "Actual Healthy"],
                        text=[[f"TP: {report.true_positives}", f"FN: {report.false_negatives}"], [f"FP: {report.false_positives}", f"TN: {report.true_negatives}"]],
                        texttemplate="%{text}",
                        colorscale="Blues",
                        showscale=False,
                    )
                )
                fig_cm.update_layout(title="Confusion Matrix (30 Labeled Rows)", height=340)
                st.plotly_chart(fig_cm, width="stretch")

            with detail_col:
                bm_df = pd.DataFrame(
                    [
                        {
                            "ID": r.entity_id,
                            "Entity": r.entity_name,
                            "Outcome": r.outcome,
                            "Expected Waste": r.expected_is_waste,
                            "Predicted Waste": r.predicted_is_waste,
                            "Expected Risk": r.expected_risk,
                            "Predicted Risk": r.predicted_risk,
                            "Notes": r.notes,
                        }
                        for r in report.rows
                    ]
                )
                st.dataframe(bm_df, width="stretch", hide_index=True, height=340)

        st.divider()
        st.subheader("📚 Ask the IT Governance & FinOps Policy Assistant (RAG + Tool Calling)")
        q_col1, q_col2 = st.columns([3, 1])
        user_q = q_col1.text_input(
            "Ask a policy question",
            value="What should we do before touching the CEO's assistant's licence or a low-CPU prod server?",
        )
        if q_col2.button("Ask Policy RAG", width="stretch") and user_q.strip():
            qa = answer_policy_question(user_q)
            st.caption(f"Answered via `{qa['mode']}` | Citations: {', '.join(qa['citations'])}")
            st.markdown(qa["answer"])


if __name__ == "__main__":
    main()
