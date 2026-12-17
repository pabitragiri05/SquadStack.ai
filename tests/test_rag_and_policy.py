"""Tests for RAG knowledge base retrieval and policy-grounded risk overrides."""

from __future__ import annotations

from cloudsaver.llm import assess_finding_with_rag
from cloudsaver.models import Finding
from cloudsaver.rag import PolicyRetriever
from cloudsaver.tools import answer_policy_question


def test_rag_retrieves_executive_and_prod_policies() -> None:
    retriever = PolicyRetriever()
    assert len(retriever.chunks) >= 8

    exec_chunks = retriever.retrieve("CEO Executive Assistant inactive licence", top_k=3)
    assert any("it_governance_policy.md" in c.source_file for c in exec_chunks)
    assert any("Executive" in c.section_title for c in exec_chunks)

    prod_chunks = retriever.retrieve("Production VM low CPU failover DR standby", top_k=3)
    assert any("cloud_finops_policy.md" in c.source_file for c in prod_chunks)


def test_policy_forces_high_risk_for_ceo_assistant_and_low_for_departed() -> None:
    retriever = PolicyRetriever()

    ceo_asst = Finding(
        finding_id="FND-001",
        entity_id="USR-016",
        entity_name="Meera Deshmukh",
        entity_type="user_licence",
        category="licence_dormant",
        rule_id="LIC-002",
        rule_name="No sign-in >= 60 days",
        environment_or_dept="Executive",
        current_sku_or_type="Microsoft 365 E5",
        recommended_action="Verify inactivity with CEO",
        recommended_target="Revoke Licence",
        current_monthly_cost_inr=4750.0,
        estimated_monthly_saving_inr=4750.0,
        estimated_annual_saving_inr=57000.0,
        owner_name="CEO",
        owner_email="ceo@meridiancloud.example",
        evidence={"job_title": "CEO's Executive Assistant", "days_since_signin": 72, "vip_flag": True},
        risk_level="MEDIUM",
    )
    chunks = retriever.retrieve_for_finding(ceo_asst)
    assessed = assess_finding_with_rag(
        ceo_asst, chunks, provider_name="offline-policy-engine", llm_client=None
    )
    assert assessed.risk_level == "HIGH"
    assert assessed.requires_executive_signoff is True
    assert len(assessed.policy_citations) >= 1

    departed = Finding(
        finding_id="FND-002",
        entity_id="USR-001",
        entity_name="Aarav Sharma",
        entity_type="user_licence",
        category="licence_departed",
        rule_id="LIC-001",
        rule_name="Departed employee",
        environment_or_dept="Sales",
        current_sku_or_type="Microsoft 365 E3",
        recommended_action="Revoke licence",
        recommended_target="Revoke Licence",
        current_monthly_cost_inr=2990.0,
        estimated_monthly_saving_inr=2990.0,
        estimated_annual_saving_inr=35880.0,
        owner_name="Nidhi Kapoor",
        owner_email="nidhi@meridiancloud.example",
        evidence={"employment_status": "Departed", "vip_flag": False, "legal_hold": False},
        risk_level="LOW",
    )
    dep_assessed = assess_finding_with_rag(
        departed, retriever.retrieve_for_finding(departed), provider_name="offline-policy-engine", llm_client=None
    )
    assert dep_assessed.risk_level == "LOW"
    assert "Safe to remove" in dep_assessed.ai_explanation


def test_policy_qa_returns_citations() -> None:
    res = answer_policy_question("Can we delete an unattached production disk without a snapshot?")
    assert res["citations"]
    assert "answer" in res and len(res["answer"]) > 20
