"""Deterministic pandas rules engine for CloudSaver.

All financial math, utilization comparisons, and waste counts happen here in Python/pandas.
LLMs never compute costs or savings numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import pandas as pd

from cloudsaver.config import load_pricing_config
from cloudsaver.models import Finding


@dataclass
class AnalysisOutput:
    """Deterministic output returned by the pandas analyzer."""

    findings: list[Finding]
    total_users_scanned: int
    total_cloud_resources_scanned: int
    total_monthly_spend_inr: float
    total_licence_spend_inr: float
    total_cloud_spend_inr: float
    planned_monthly_saving_inr: float
    planned_annual_saving_inr: float
    reference_date: str
    users_df: pd.DataFrame
    cloud_df: pd.DataFrame


def _clean_str(val: Any, default: str = "") -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    text = str(val).strip()
    return default if text.lower() in {"nan", "none", "null", "n/a", ""} else text


def _clean_float(val: Any, default: float = 0.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    text = _clean_str(val).lower()
    return text in {"true", "1", "yes", "y"}


def _parse_apps(apps_raw: Any) -> list[str]:
    text = _clean_str(apps_raw)
    if not text:
        return []
    separators_normalized = text.replace(";", ",").replace("|", ",")
    return [item.strip() for item in separators_normalized.split(",") if item.strip()]


def _compute_days_since(date_str: str, ref_date: date) -> int | None:
    cleaned = _clean_str(date_str)
    if not cleaned or cleaned.lower() == "never":
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(cleaned[:10], fmt).date()
            return max(0, (ref_date - parsed).days)
        except ValueError:
            continue
    parsed_ts = pd.to_datetime(cleaned, errors="coerce")
    if pd.isna(parsed_ts):
        return None
    return max(0, (ref_date - parsed_ts.date()).days)


def analyze_dataframes(
    users_df: pd.DataFrame,
    cloud_df: pd.DataFrame,
    reference_date: date | str | None = None,
    inactive_days_threshold: int | None = None,
    low_cpu_percent_threshold: float | None = None,
    burst_max_cpu_guard_percent: float | None = None,
    pricing_config: dict[str, Any] | None = None,
) -> AnalysisOutput:
    """Analyze M365 user licences and Azure cloud resources deterministically using pandas."""
    cfg = pricing_config or load_pricing_config()
    thresholds = cfg.get("thresholds", {})
    sku_catalog: dict[str, dict[str, Any]] = cfg.get("microsoft_365_skus", {})
    basic_only_apps = {a.lower() for a in cfg.get("basic_only_apps", ["outlook", "exchange online"])}
    cloud_factors = cfg.get("cloud_savings_factors", {})

    inactive_days = (
        inactive_days_threshold
        if inactive_days_threshold is not None
        else int(thresholds.get("inactive_sign_in_days", 60))
    )
    low_cpu = (
        low_cpu_percent_threshold
        if low_cpu_percent_threshold is not None
        else float(thresholds.get("low_cpu_percent", 5.0))
    )
    burst_guard = (
        burst_max_cpu_guard_percent
        if burst_max_cpu_guard_percent is not None
        else float(thresholds.get("burst_peak_cpu_guard_percent", 50.0))
    )
    zombie_cpu = float(thresholds.get("zombie_vm_cpu_percent", 1.5))
    zombie_days = int(thresholds.get("zombie_vm_idle_days", 45))

    if reference_date is None:
        ref_date = date.today()
    elif isinstance(reference_date, str):
        ref_date = datetime.strptime(reference_date[:10], "%Y-%m-%d").date()
    else:
        ref_date = reference_date

    users_clean = users_df.copy()
    cloud_clean = cloud_df.copy()

    # Normalize column names safely
    users_clean.columns = [str(c).strip().lower() for c in users_clean.columns]
    cloud_clean.columns = [str(c).strip().lower() for c in cloud_clean.columns]

    findings: list[Finding] = []
    finding_idx = 1

    # --- 1. Users & Microsoft 365 Licences Analysis ---
    total_licence_spend = 0.0
    if not users_clean.empty:
        # Resolve exact SKU pricing deterministically via licence_prices.json
        def _resolve_user_cost(row: pd.Series) -> float:
            sku = _clean_str(row.get("licence_sku"))
            if sku in sku_catalog:
                return float(sku_catalog[sku]["monthly_inr"])
            return _clean_float(row.get("monthly_cost_inr"), 0.0)

        users_clean["resolved_monthly_cost_inr"] = users_clean.apply(_resolve_user_cost, axis=1)
        users_clean["days_since_signin"] = users_clean.apply(
            lambda r: _compute_days_since(_clean_str(r.get("last_sign_in_date")), ref_date),
            axis=1,
        )
        total_licence_spend = float(users_clean["resolved_monthly_cost_inr"].sum())

        departed_statuses = {"departed", "terminated", "offboarded", "inactive"}
        leave_statuses = {
            "parental leave",
            "medical leave",
            "sabbatical",
            "approved leave",
            "on leave",
        }
        exec_keywords = (
            "ceo",
            "cfo",
            "cto",
            "coo",
            "chro",
            "chief",
            "vice president",
            "vp",
            "executive assistant",
            "ceo's assistant",
            "board",
            "founder",
            "managing director",
        )

        for _, row in users_clean.iterrows():
            user_id = _clean_str(row.get("user_id"), f"USR-{finding_idx:03d}")
            full_name = _clean_str(row.get("full_name"), user_id)
            email = _clean_str(row.get("email"), "unknown@company.example")
            dept = _clean_str(row.get("department"), "General")
            job_title = _clean_str(row.get("job_title"), "Employee")
            emp_status = _clean_str(row.get("employment_status"), "Active").lower()
            manager_name = _clean_str(row.get("manager_name"), "IT Operations")
            manager_email = _clean_str(row.get("manager_email"), email)
            sku = _clean_str(row.get("licence_sku"), "Unassigned")
            cost_inr = float(row.get("resolved_monthly_cost_inr", 0.0))
            last_signin_raw = _clean_str(row.get("last_sign_in_date"), "Never")
            days_inactive = row.get("days_since_signin")
            days_inactive_int = None if pd.isna(days_inactive) else int(days_inactive)
            apps_list = _parse_apps(row.get("apps_used"))
            apps_lower = {a.lower() for a in apps_list}
            tags = _clean_str(row.get("tags")).lower()
            vip_flag = _parse_bool(row.get("vip_flag")) or any(
                kw in job_title.lower() for kw in exec_keywords
            )

            is_service_account = (
                user_id.lower().startswith("svc-")
                or email.lower().startswith("svc-")
                or full_name.lower().startswith("svc-")
                or "service-account" in tags
                or "service account" in job_title.lower()
            )
            has_legal_hold = "legal-hold" in tags or "compliance-hold" in tags

            if cost_inr <= 0.0 or sku.lower() in {"unassigned", "none", ""}:
                continue

            # Rule LIC-001: Departed employee still holding paid licence
            if emp_status in departed_statuses:
                owner_nm = manager_name if manager_name else "IT Helpdesk"
                owner_em = manager_email if manager_email else email
                findings.append(
                    Finding(
                        finding_id=f"FND-{finding_idx:03d}",
                        entity_id=user_id,
                        entity_name=full_name,
                        entity_type="user_licence",
                        category="licence_departed",
                        rule_id="LIC-001",
                        rule_name="Paid licence assigned to departed employee",
                        environment_or_dept=dept,
                        current_sku_or_type=sku,
                        recommended_action=f"Revoke {sku} licence from departed user {full_name}",
                        recommended_target="Revoke Licence",
                        current_monthly_cost_inr=round(cost_inr, 2),
                        estimated_monthly_saving_inr=round(cost_inr, 2),
                        estimated_annual_saving_inr=round(cost_inr * 12, 2),
                        owner_name=owner_nm,
                        owner_email=owner_em,
                        evidence={
                            "employment_status": _clean_str(row.get("employment_status")),
                            "job_title": job_title,
                            "last_sign_in_date": last_signin_raw,
                            "days_since_signin": days_inactive_int,
                            "vip_flag": vip_flag,
                            "legal_hold": has_legal_hold,
                            "tags": tags,
                        },
                        risk_level="HIGH" if has_legal_hold else "LOW",
                    )
                )
                finding_idx += 1
                continue

            # Guard: Approved Leave (Parental, Medical, Sabbatical) -> never flag
            if emp_status in leave_statuses:
                continue

            # Guard: Service accounts authenticate via tokens without interactive browser login
            if is_service_account:
                continue

            # Rule LIC-002: Active user with no sign-in >= inactive_days (or never signed in and > inactive_days)
            if days_inactive_int is not None and days_inactive_int >= inactive_days:
                findings.append(
                    Finding(
                        finding_id=f"FND-{finding_idx:03d}",
                        entity_id=user_id,
                        entity_name=full_name,
                        entity_type="user_licence",
                        category="licence_dormant",
                        rule_id="LIC-002",
                        rule_name=f"No M365 sign-in for >= {inactive_days} days",
                        environment_or_dept=dept,
                        current_sku_or_type=sku,
                        recommended_action=f"Confirm inactivity ({days_inactive_int}d) with {manager_name} and revoke {sku}",
                        recommended_target="Revoke Licence (After Owner Check)",
                        current_monthly_cost_inr=round(cost_inr, 2),
                        estimated_monthly_saving_inr=round(cost_inr, 2),
                        estimated_annual_saving_inr=round(cost_inr * 12, 2),
                        owner_name=manager_name,
                        owner_email=manager_email,
                        evidence={
                            "employment_status": _clean_str(row.get("employment_status"), "Active"),
                            "job_title": job_title,
                            "last_sign_in_date": last_signin_raw,
                            "days_since_signin": days_inactive_int,
                            "apps_used": apps_list,
                            "vip_flag": vip_flag,
                            "legal_hold": has_legal_hold,
                            "tags": tags,
                        },
                        risk_level="HIGH" if (vip_flag or has_legal_hold) else "MEDIUM",
                    )
                )
                finding_idx += 1
                continue

            # Rule LIC-003: Active user on expensive SKU using only basic email apps
            sku_meta = sku_catalog.get(sku, {})
            if sku_meta.get("overlicensed_if_basic_only") and apps_lower:
                if apps_lower.issubset(basic_only_apps):
                    target_sku = sku_meta.get("recommended_basic_sku") or "Exchange Online Plan 1"
                    target_cost = float(sku_catalog.get(target_sku, {}).get("monthly_inr", 330.0))
                    saving = max(0.0, round(cost_inr - target_cost, 2))
                    if saving > 0.0:
                        findings.append(
                            Finding(
                                finding_id=f"FND-{finding_idx:03d}",
                                entity_id=user_id,
                                entity_name=full_name,
                                entity_type="user_licence",
                                category="licence_overlicensed",
                                rule_id="LIC-003",
                                rule_name="Expensive enterprise licence with email-only usage",
                                environment_or_dept=dept,
                                current_sku_or_type=sku,
                                recommended_action=f"Downgrade {full_name} from {sku} to {target_sku}",
                                recommended_target=f"Downgrade to {target_sku}",
                                current_monthly_cost_inr=round(cost_inr, 2),
                                estimated_monthly_saving_inr=saving,
                                estimated_annual_saving_inr=round(saving * 12, 2),
                                owner_name=full_name if not vip_flag else manager_name,
                                owner_email=email if not vip_flag else manager_email,
                                evidence={
                                    "employment_status": _clean_str(row.get("employment_status"), "Active"),
                                    "job_title": job_title,
                                    "last_sign_in_date": last_signin_raw,
                                    "days_since_signin": days_inactive_int,
                                    "apps_used": apps_list,
                                    "target_sku": target_sku,
                                    "target_monthly_cost_inr": target_cost,
                                    "vip_flag": vip_flag,
                                    "tags": tags,
                                },
                                risk_level="HIGH" if (vip_flag or dept.lower() in {"security", "legal", "executive"}) else "MEDIUM",
                            )
                        )
                        finding_idx += 1

    # --- 2. Azure Cloud Resources Analysis ---
    total_cloud_spend = 0.0
    if not cloud_clean.empty:
        cloud_clean["resolved_monthly_cost_inr"] = cloud_clean.apply(
            lambda r: _clean_float(r.get("monthly_cost_inr"), 0.0), axis=1
        )
        total_cloud_spend = float(cloud_clean["resolved_monthly_cost_inr"].sum())

        non_prod_envs = {"dev", "test", "qa", "staging", "sandbox", "non-prod", "uat"}

        for _, row in cloud_clean.iterrows():
            res_id = _clean_str(row.get("resource_id"), f"AZ-{finding_idx:03d}")
            res_name = _clean_str(row.get("resource_name"), res_id)
            res_type = _clean_str(row.get("resource_type"), "Virtual Machine")
            res_type_lower = res_type.lower()
            env = _clean_str(row.get("environment"), "dev")
            env_lower = env.lower()
            owner_name = _clean_str(row.get("owner_name"), "Cloud Ops")
            owner_email = _clean_str(row.get("owner_email"), "cloudops@company.example")
            sku_tier = _clean_str(row.get("sku"), res_type)
            avg_cpu = _clean_float(row.get("avg_cpu_percent"), 0.0)
            max_cpu = _clean_float(row.get("max_cpu_percent"), avg_cpu)
            attached_to = _clean_str(row.get("attached_to"), "")
            power_state = _clean_str(row.get("power_state"), "Running").lower()
            days_idle = int(_clean_float(row.get("days_idle"), 0))
            cost_inr = float(row.get("resolved_monthly_cost_inr", 0.0))
            tags = _clean_str(row.get("tags")).lower()

            if cost_inr <= 0.0:
                continue

            is_non_prod = env_lower in non_prod_envs
            is_dr_standby = any(k in tags or k in res_name.lower() for k in ("dr", "standby", "failover"))

            # Rule AZ-001: Unattached Managed Disk
            if "disk" in res_type_lower and (not attached_to or power_state == "unattached"):
                factor = float(cloud_factors.get("orphaned_disk_delete_pct", 1.0))
                saving = round(cost_inr * factor, 2)
                risk = "LOW" if is_non_prod else "MEDIUM"
                findings.append(
                    Finding(
                        finding_id=f"FND-{finding_idx:03d}",
                        entity_id=res_id,
                        entity_name=res_name,
                        entity_type="cloud_resource",
                        category="cloud_orphaned_disk",
                        rule_id="AZ-001",
                        rule_name="Orphaned managed disk attached to nothing",
                        environment_or_dept=env,
                        current_sku_or_type=f"{res_type} ({sku_tier})",
                        recommended_action=f"Take cold snapshot if needed and delete unattached disk {res_name}",
                        recommended_target="Snapshot & Delete Disk",
                        current_monthly_cost_inr=round(cost_inr, 2),
                        estimated_monthly_saving_inr=saving,
                        estimated_annual_saving_inr=round(saving * 12, 2),
                        owner_name=owner_name,
                        owner_email=owner_email,
                        evidence={
                            "resource_type": res_type,
                            "environment": env,
                            "attached_to": "None (Unattached)",
                            "days_idle": days_idle,
                            "tags": tags,
                        },
                        risk_level=risk,
                    )
                )
                finding_idx += 1
                continue

            # Rule AZ-002: Unattached Public IP
            if "public ip" in res_type_lower and (not attached_to or power_state == "unattached"):
                factor = float(cloud_factors.get("unattached_public_ip_release_pct", 1.0))
                saving = round(cost_inr * factor, 2)
                findings.append(
                    Finding(
                        finding_id=f"FND-{finding_idx:03d}",
                        entity_id=res_id,
                        entity_name=res_name,
                        entity_type="cloud_resource",
                        category="cloud_unattached_ip",
                        rule_id="AZ-002",
                        rule_name="Unattached Static Public IP incurring idle charge",
                        environment_or_dept=env,
                        current_sku_or_type=f"{res_type} ({sku_tier})",
                        recommended_action=f"Release unattached static Public IP {res_name}",
                        recommended_target="Release Public IP",
                        current_monthly_cost_inr=round(cost_inr, 2),
                        estimated_monthly_saving_inr=saving,
                        estimated_annual_saving_inr=round(saving * 12, 2),
                        owner_name=owner_name,
                        owner_email=owner_email,
                        evidence={
                            "resource_type": res_type,
                            "environment": env,
                            "attached_to": "None (Unattached)",
                            "days_idle": days_idle,
                            "tags": tags,
                        },
                        risk_level="LOW",
                    )
                )
                finding_idx += 1
                continue

            # Rule AZ-003: Idle / Low-CPU Virtual Machine
            if ("virtual machine" in res_type_lower or res_type_lower == "vm") and power_state != "deallocated":
                if avg_cpu < low_cpu:
                    # Burst workload guard: skip if max CPU indicates active scheduled peaks
                    if max_cpu >= burst_guard:
                        continue

                    if is_non_prod and avg_cpu < zombie_cpu and days_idle >= zombie_days:
                        factor = float(cloud_factors.get("zombie_nonprod_vm_decommission_pct", 1.0))
                        target = "Decommission / Deallocate Zombie VM"
                        action = (
                            f"Deallocate abandoned {env} VM {res_name} "
                            f"(avg CPU {avg_cpu:.1f}%, idle {days_idle}d)"
                        )
                        risk = "LOW"
                    elif is_non_prod:
                        factor = float(cloud_factors.get("idle_nonprod_vm_auto_shutdown_pct", 0.65))
                        target = "Enable Overnight/Weekend Auto-Shutdown (65%)"
                        action = (
                            f"Schedule overnight & weekend shutdown on {env} VM {res_name} "
                            f"(avg CPU {avg_cpu:.1f}%)"
                        )
                        risk = "MEDIUM"
                    else:
                        factor = float(cloud_factors.get("idle_prod_vm_rightsize_pct", 0.50))
                        target = "Right-Size Production VM (Owner Review)"
                        action = (
                            f"Review prod VM {res_name} (avg CPU {avg_cpu:.1f}%, max {max_cpu:.1f}%) "
                            "for DR role or SKU right-sizing"
                        )
                        risk = "HIGH"

                    saving = round(cost_inr * factor, 2)
                    findings.append(
                        Finding(
                            finding_id=f"FND-{finding_idx:03d}",
                            entity_id=res_id,
                            entity_name=res_name,
                            entity_type="cloud_resource",
                            category="cloud_idle_vm",
                            rule_id="AZ-003",
                            rule_name=f"Server utilization below {low_cpu:.0f}% average CPU",
                            environment_or_dept=env,
                            current_sku_or_type=f"{res_type} ({sku_tier})",
                            recommended_action=action,
                            recommended_target=target,
                            current_monthly_cost_inr=round(cost_inr, 2),
                            estimated_monthly_saving_inr=saving,
                            estimated_annual_saving_inr=round(saving * 12, 2),
                            owner_name=owner_name,
                            owner_email=owner_email,
                            evidence={
                                "resource_type": res_type,
                                "environment": env,
                                "avg_cpu_percent": avg_cpu,
                                "max_cpu_percent": max_cpu,
                                "days_idle": days_idle,
                                "power_state": power_state,
                                "is_dr_standby": is_dr_standby,
                                "tags": tags,
                            },
                            risk_level=risk,
                        )
                    )
                    finding_idx += 1
                    continue

            # Rule AZ-004: Idle App Service Plan
            if "app service" in res_type_lower and avg_cpu < low_cpu and max_cpu < burst_guard:
                factor = float(cloud_factors.get("idle_app_service_downgrade_pct", 0.60))
                saving = round(cost_inr * factor, 2)
                risk = "MEDIUM" if is_non_prod else "HIGH"
                findings.append(
                    Finding(
                        finding_id=f"FND-{finding_idx:03d}",
                        entity_id=res_id,
                        entity_name=res_name,
                        entity_type="cloud_resource",
                        category="cloud_idle_app_service",
                        rule_id="AZ-004",
                        rule_name=f"App Service Plan below {low_cpu:.0f}% average CPU",
                        environment_or_dept=env,
                        current_sku_or_type=f"{res_type} ({sku_tier})",
                        recommended_action=f"Scale down underutilized App Service {res_name} (avg CPU {avg_cpu:.1f}%)",
                        recommended_target="Scale Down App Service Tier",
                        current_monthly_cost_inr=round(cost_inr, 2),
                        estimated_monthly_saving_inr=saving,
                        estimated_annual_saving_inr=round(saving * 12, 2),
                        owner_name=owner_name,
                        owner_email=owner_email,
                        evidence={
                            "resource_type": res_type,
                            "environment": env,
                            "avg_cpu_percent": avg_cpu,
                            "max_cpu_percent": max_cpu,
                            "days_idle": days_idle,
                            "tags": tags,
                        },
                        risk_level=risk,
                    )
                )
                finding_idx += 1

    total_spend = round(total_licence_spend + total_cloud_spend, 2)
    planned_monthly = round(sum(f.estimated_monthly_saving_inr for f in findings), 2)
    planned_annual = round(planned_monthly * 12, 2)

    return AnalysisOutput(
        findings=findings,
        total_users_scanned=len(users_clean),
        total_cloud_resources_scanned=len(cloud_clean),
        total_monthly_spend_inr=total_spend,
        total_licence_spend_inr=round(total_licence_spend, 2),
        total_cloud_spend_inr=round(total_cloud_spend, 2),
        planned_monthly_saving_inr=planned_monthly,
        planned_annual_saving_inr=planned_annual,
        reference_date=ref_date.isoformat(),
        users_df=users_clean,
        cloud_df=cloud_clean,
    )
