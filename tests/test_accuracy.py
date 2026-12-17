"""Tests for the 30-row ground-truth accuracy benchmark."""

from __future__ import annotations

from cloudsaver.evaluator import run_benchmark_evaluation


def test_30_row_benchmark_accuracy() -> None:
    report = run_benchmark_evaluation(reference_date="2026-12-08", use_llm=False)

    assert report.total_rows == 30
    assert report.expected_waste_count == 20
    assert report.true_positives >= 19
    assert report.false_positives <= 1
    assert report.recall >= 0.90
    assert report.precision >= 0.90
    assert report.risk_accuracy_on_tp >= 0.95
    assert "Caught" in report.headline
