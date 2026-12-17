"""Unit tests for deterministic pandas analyzer rules and zero-double-counting guards."""

from __future__ import annotations

from datetime import date

import pandas as pd

from cloudsaver.analyzer import analyze_dataframes
from cloudsaver.config import get_settings


def test_sample_dataset_finds_34_items_and_exact_totals() -> None:
    data_dir = get_settings().data_dir
    users_df = pd.read_csv(data_dir / "sample_users_licences.csv")
    cloud_df = pd.read_csv(data_dir / "sample_cloud_resources.csv")

    assert len(users_df) == 200
    assert len(cloud_df) == 30

    out = analyze_dataframes(users_df, cloud_df, reference_date=date(2026, 12, 8))

    assert out.total_users_scanned == 200
    assert out.total_cloud_resources_scanned == 30
    assert len(out.findings) == 34

    entity_ids = [f.entity_id for f in out.findings]
    # Zero double-counting: every entity appears at most once
    assert len(entity_ids) == len(set(entity_ids))

    # Protected negative controls must NOT be flagged
    assert "USR-025" not in entity_ids  # Parental Leave
    assert "svc-ci-deploy" not in entity_ids  # Service account
    assert "AZ-RES-011" not in entity_ids  # Burst batch prod VM (avg 3.9%, peak 88.5%)
    assert "AZ-RES-024" not in entity_ids  # Already deallocated VM

    assert out.planned_monthly_saving_inr > 0
    assert round(out.planned_monthly_saving_inr * 12, 2) == out.planned_annual_saving_inr


def test_overlicensed_e5_email_only_math() -> None:
    users_df = pd.DataFrame(
        [
            {
                "user_id": "U-1",
                "full_name": "Test Exec",
                "email": "exec@test.example",
                "department": "Sales",
                "job_title": "Sales Manager",
                "employment_status": "Active",
                "manager_name": "Director",
                "manager_email": "dir@test.example",
                "licence_sku": "Microsoft 365 E5",
                "last_sign_in_date": "2026-12-05",
                "apps_used": "Outlook",
                "vip_flag": False,
                "tags": "",
            }
        ]
    )
    out = analyze_dataframes(users_df, pd.DataFrame(), reference_date="2026-12-08")
    assert len(out.findings) == 1
    f = out.findings[0]
    assert f.category == "licence_overlicensed"
    # Microsoft 365 E5 (4750) -> Exchange Online Plan 1 (330) = 4420
    assert f.current_monthly_cost_inr == 4750.0
    assert f.estimated_monthly_saving_inr == 4420.0
    assert f.estimated_annual_saving_inr == 53040.0
