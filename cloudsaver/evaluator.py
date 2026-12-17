"""Accuracy benchmark evaluator against the 30-row labeled ground-truth dataset."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from cloudsaver.analyzer import analyze_dataframes
from cloudsaver.config import get_settings
from cloudsaver.llm import assess_finding_with_rag
from cloudsaver.models import BenchmarkReport, BenchmarkRowResult
from cloudsaver.rag import PolicyRetriever


def run_benchmark_evaluation(
    benchmark_users_path: Path | None = None,
    benchmark_resources_path: Path | None = None,
    ground_truth_path: Path | None = None,
    reference_date: str = "2026-12-08",
    use_llm: bool = False,
) -> BenchmarkReport:
    """Evaluate CloudSaver detection and policy risk accuracy on the 30-row labeled dataset."""
    data_dir = get_settings().data_dir
    users_path = benchmark_users_path or (data_dir / "benchmark_users.csv")
    resources_path = benchmark_resources_path or (data_dir / "benchmark_resources.csv")
    gt_path = ground_truth_path or (data_dir / "benchmark_ground_truth.csv")

    users_df = pd.read_csv(users_path)
    cloud_df = pd.read_csv(resources_path)
    gt_df = pd.read_csv(gt_path)

    analysis = analyze_dataframes(
        users_df=users_df,
        cloud_df=cloud_df,
        reference_date=reference_date,
    )

    retriever = PolicyRetriever()
    provider_override = "offline-policy-engine" if not use_llm else None
    enriched_findings = [
        assess_finding_with_rag(
            finding=f,
            policy_chunks=retriever.retrieve_for_finding(f, top_k=3),
            provider_name=provider_override,
            llm_client=None if not use_llm else None,
        )
        for f in analysis.findings
    ]
    finding_by_entity = {f.entity_id: f for f in enriched_findings}

    rows: list[BenchmarkRowResult] = []
    tp = tn = fp = fn = 0
    risk_matches = 0
    expected_total_saving = 0.0
    predicted_total_saving = 0.0

    for _, gt in gt_df.iterrows():
        entity_id = str(gt["entity_id"]).strip()
        entity_name = str(gt["entity_name"]).strip()
        entity_type = str(gt["entity_type"]).strip()
        exp_waste = str(gt["expected_is_waste"]).strip().lower() in {"true", "1", "yes"}
        exp_cat = str(gt.get("expected_category", "none")).strip()
        exp_risk = str(gt.get("expected_risk", "NONE")).strip().upper()
        exp_saving = float(gt.get("expected_saving_inr", 0.0))
        notes = str(gt.get("notes", "")).strip()

        pred_finding = finding_by_entity.get(entity_id)
        pred_waste = pred_finding is not None
        pred_cat = pred_finding.category if pred_finding else "none"
        pred_risk = pred_finding.risk_level if pred_finding else "NONE"
        pred_saving = pred_finding.estimated_monthly_saving_inr if pred_finding else 0.0

        expected_total_saving += exp_saving
        predicted_total_saving += pred_saving

        if exp_waste and pred_waste:
            outcome = "TP"
            tp += 1
        elif (not exp_waste) and (not pred_waste):
            outcome = "TN"
            tn += 1
        elif (not exp_waste) and pred_waste:
            outcome = "FP"
            fp += 1
        else:
            outcome = "FN"
            fn += 1

        risk_match = (pred_risk == exp_risk) if (exp_waste and pred_waste) else (not exp_waste and not pred_waste)
        if exp_waste and pred_waste and pred_risk == exp_risk:
            risk_matches += 1

        rows.append(
            BenchmarkRowResult(
                entity_id=entity_id,
                entity_name=entity_name,
                entity_type=entity_type,  # type: ignore[arg-type]
                expected_is_waste=exp_waste,
                predicted_is_waste=pred_waste,
                expected_category=exp_cat,
                predicted_category=pred_cat,
                expected_risk=exp_risk,
                predicted_risk=pred_risk,
                expected_saving_inr=round(exp_saving, 2),
                predicted_saving_inr=round(pred_saving, 2),
                outcome=outcome,  # type: ignore[arg-type]
                risk_match=risk_match,
                notes=notes,
            )
        )

    total_rows = len(rows)
    expected_waste_count = tp + fn
    predicted_waste_count = tp + fp
    precision = round(tp / predicted_waste_count, 4) if predicted_waste_count > 0 else 0.0
    recall = round(tp / expected_waste_count, 4) if expected_waste_count > 0 else 0.0
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if (precision + recall) > 0
        else 0.0
    )
    accuracy = round((tp + tn) / total_rows, 4) if total_rows > 0 else 0.0
    risk_acc = round(risk_matches / tp, 4) if tp > 0 else 0.0

    headline = (
        f"Caught {tp} of {expected_waste_count} wasteful items "
        f"and wrongly flagged {fp} healthy item{'s' if fp != 1 else ''} "
        f"(Recall {recall*100:.1f}%, Precision {precision*100:.1f}%, Risk Match {risk_acc*100:.1f}%)"
    )

    return BenchmarkReport(
        total_rows=total_rows,
        expected_waste_count=expected_waste_count,
        predicted_waste_count=predicted_waste_count,
        true_positives=tp,
        true_negatives=tn,
        false_positives=fp,
        false_negatives=fn,
        precision=precision,
        recall=recall,
        f1_score=f1,
        accuracy=accuracy,
        risk_accuracy_on_tp=risk_acc,
        expected_total_saving_inr=round(expected_total_saving, 2),
        predicted_total_saving_inr=round(predicted_total_saving, 2),
        headline=headline,
        rows=rows,
    )
