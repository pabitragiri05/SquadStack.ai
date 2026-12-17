"""Pydantic domain models for CloudSaver analysis, RAG, planning, and tracking."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevel = Literal["LOW", "MEDIUM", "HIGH"]
ApprovalStatus = Literal["PENDING", "APPROVED", "REJECTED"]
TaskStatus = Literal["OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
EntityType = Literal["user_licence", "cloud_resource"]
WasteCategory = Literal[
    "licence_departed",
    "licence_dormant",
    "licence_overlicensed",
    "cloud_idle_vm",
    "cloud_orphaned_disk",
    "cloud_unattached_ip",
    "cloud_idle_app_service",
]


class PolicyChunk(BaseModel):
    """A section chunk retrieved from the client's IT governance / FinOps knowledge base."""

    chunk_id: str
    source_file: str
    section_title: str
    content: str
    score: float = 0.0

    @property
    def citation(self) -> str:
        return f"{self.source_file} § {self.section_title}"


class Finding(BaseModel):
    """A deterministic waste finding enriched with RAG policy citations and LLM risk narrative."""

    finding_id: str
    entity_id: str
    entity_name: str
    entity_type: EntityType
    category: WasteCategory
    rule_id: str
    rule_name: str
    environment_or_dept: str
    current_sku_or_type: str
    recommended_action: str
    recommended_target: str

    # Deterministic financial numbers (computed exclusively by pandas)
    current_monthly_cost_inr: float = Field(ge=0.0)
    estimated_monthly_saving_inr: float = Field(ge=0.0)
    estimated_annual_saving_inr: float = Field(ge=0.0)

    owner_name: str
    owner_email: str
    evidence: dict[str, Any] = Field(default_factory=dict)

    # Policy & AI assessment fields
    risk_level: RiskLevel = "MEDIUM"
    ai_explanation: str = ""
    policy_citations: list[str] = Field(default_factory=list)
    policy_snippets: list[PolicyChunk] = Field(default_factory=list)
    approval_tier: str = "Tier 1 (IT Ops)"
    requires_executive_signoff: bool = False
    generated_by: str = "pending"


class PlanItem(BaseModel):
    """Prioritized remediation project plan item tied to a finding and human approval state."""

    plan_item_id: str
    finding_id: str
    entity_id: str
    entity_name: str
    category: WasteCategory
    wave: Literal[
        "Wave 1: Quick Wins",
        "Wave 2: Optimization & Right-Sizing",
        "Wave 3: Policy-Gated Review",
    ]
    wave_number: int = Field(ge=1, le=3)
    priority_rank: int = Field(ge=1)
    owner_name: str
    owner_email: str
    recommended_action: str
    estimated_monthly_saving_inr: float = Field(ge=0.0)
    risk_level: RiskLevel
    sla_days: int = Field(ge=1)
    deadline: str
    approval_status: ApprovalStatus = "PENDING"
    decision_note: str = ""


class EmailDraft(BaseModel):
    """Approval-gated email communication drafted for a resource/licence owner."""

    email_id: str
    finding_id: str
    plan_item_id: str
    recipient_name: str
    recipient_email: str
    subject: str
    body: str
    status: Literal["DRAFT", "QUEUED_DISPATCHED", "CANCELLED"] = "QUEUED_DISPATCHED"
    generated_by: str = "offline-policy-engine"
    created_at: str


class RemediationTask(BaseModel):
    """Approval-gated remediation ticket stored in the SQLite savings tracker."""

    task_id: str
    finding_id: str
    plan_item_id: str
    title: str
    description: str
    wave: str
    owner_name: str
    owner_email: str
    priority: Literal["High", "Medium", "Low"]
    deadline: str
    estimated_monthly_saving_inr: float = Field(ge=0.0)
    realized_monthly_saving_inr: float = Field(ge=0.0, default=0.0)
    status: TaskStatus = "OPEN"
    created_at: str


class AuditSummary(BaseModel):
    """Aggregated deterministic metrics for an audit run."""

    run_id: str
    created_at: str
    reference_date: str
    total_users_scanned: int
    total_cloud_resources_scanned: int
    total_monthly_spend_inr: float
    total_findings: int
    licence_findings_count: int
    cloud_findings_count: int
    planned_monthly_saving_inr: float
    planned_annual_saving_inr: float
    potential_waste_pct: float
    approved_monthly_saving_inr: float = 0.0
    achieved_monthly_saving_inr: float = 0.0
    wave_breakdown: dict[str, dict[str, float | int]] = Field(default_factory=dict)
    category_breakdown: dict[str, float] = Field(default_factory=dict)


class BenchmarkRowResult(BaseModel):
    """Per-row comparison against human ground truth in the 30-row benchmark."""

    entity_id: str
    entity_name: str
    entity_type: EntityType
    expected_is_waste: bool
    predicted_is_waste: bool
    expected_category: str
    predicted_category: str
    expected_risk: str
    predicted_risk: str
    expected_saving_inr: float
    predicted_saving_inr: float
    outcome: Literal["TP", "TN", "FP", "FN"]
    risk_match: bool
    notes: str = ""


class BenchmarkReport(BaseModel):
    """Evaluation summary over the 30-row labeled benchmark dataset."""

    total_rows: int
    expected_waste_count: int
    predicted_waste_count: int
    true_positives: int
    true_negatives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1_score: float
    accuracy: float
    risk_accuracy_on_tp: float
    expected_total_saving_inr: float
    predicted_total_saving_inr: float
    headline: str
    rows: list[BenchmarkRowResult]
