"""Generate deterministic synthetic datasets for CloudSaver demos and 30-row accuracy tests.

Generates:
1. data/sample_users_licences.csv     (200 fake M365 users)
2. data/sample_cloud_resources.csv    (30 fake Azure cloud resources)
3. data/benchmark_users.csv           (18 labeled benchmark users)
4. data/benchmark_resources.csv       (12 labeled benchmark cloud resources)
5. data/benchmark_ground_truth.csv    (30 ground-truth labels & expected risk/savings)
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
REF_DATE = date(2026, 12, 8)

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Ayaan",
    "Krishna", "Ishaan", "Ananya", "Diya", "Saanvi", "Aadhya", "Kiara", "Myra",
    "Pari", "Prisha", "Riya", "Navya", "Rohan", "Kabir", "Neha", "Priya",
    "Vikram", "Sneha", "Karan", "Pooja", "Rahul", "Meera", "Siddharth", "Tanvi",
]

LAST_NAMES = [
    "Sharma", "Verma", "Patel", "Gupta", "Iyer", "Nair", "Reddy", "Kapoor",
    "Mehta", "Joshi", "Malhotra", "Bose", "Kulkarni", "Rao", "Singh", "Desai",
]

DEPARTMENTS = [
    ("Engineering", "Ankit Verma", "ankit.verma@meridiancloud.example", "Software Engineer"),
    ("Sales", "Nidhi Kapoor", "nidhi.kapoor@meridiancloud.example", "Account Executive"),
    ("Finance", "Rajesh Iyer", "rajesh.iyer@meridiancloud.example", "Financial Analyst"),
    ("Marketing", "Simran Gill", "simran.gill@meridiancloud.example", "Growth Specialist"),
    ("Operations", "Deepak Nair", "deepak.nair@meridiancloud.example", "Operations Coordinator"),
    ("HR", "Kavita Menon", "kavita.menon@meridiancloud.example", "People Partner"),
    ("Legal", "Suresh Rao", "suresh.rao@meridiancloud.example", "Compliance Specialist"),
]

HEALTHY_APPS_BY_SKU = {
    "Microsoft 365 E5": "Outlook, Teams, SharePoint, Power BI, Defender",
    "Microsoft 365 E3": "Outlook, Teams, SharePoint, OneDrive, Excel",
    "Office 365 E3": "Outlook, Teams, SharePoint, Word, Excel",
    "Microsoft 365 Business Premium": "Outlook, Teams, OneDrive, Intune",
    "Microsoft 365 Business Standard": "Outlook, Teams, Word, Excel",
    "Microsoft 365 Business Basic": "Outlook, Teams",
    "Exchange Online Plan 1": "Outlook",
}


def _d(days_ago: int) -> str:
    return (REF_DATE - timedelta(days=days_ago)).isoformat()


def generate_demo_datasets() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create 200 fake users and 30 fake Azure resources yielding exactly 34 waste findings."""
    rng = random.Random(42)
    users_rows: list[dict] = []

    # Build 200 deterministic synthetic users:
    # - 8 Departed users still holding paid licences (7 normal LOW risk, 1 Legal Hold HIGH risk)
    # - 8 Active dormant users >= 60 days no sign-in (7 regular, 1 CEO's Executive Assistant HIGH risk)
    # - 8 Active over-licensed E5/E3 users using only Outlook/Exchange Online (7 standard MEDIUM, 1 Security/Exec HIGH)
    # - 2 Policy-protected edge cases (1 Parental Leave inactive 80d, 1 Service Account svc-ci-bot)
    # - 174 Healthy active users signing in within 1-45 days using appropriate SKUs
    for idx in range(1, 201):
        user_id = f"USR-{idx:03d}"
        first = FIRST_NAMES[(idx * 7) % len(FIRST_NAMES)]
        last = LAST_NAMES[(idx * 11) % len(LAST_NAMES)]
        full_name = f"{first} {last}"
        email = f"{first.lower()}.{last.lower()}.{idx}@meridiancloud.example"
        dept, mgr_name, mgr_email, title = DEPARTMENTS[idx % len(DEPARTMENTS)]

        # Defaults: healthy active employee
        emp_status = "Active"
        sku = rng.choice(
            [
                "Microsoft 365 Business Standard",
                "Microsoft 365 Business Basic",
                "Microsoft 365 E3",
                "Microsoft 365 Business Premium",
                "Exchange Online Plan 1",
            ]
        )
        last_signin = _d(rng.randint(0, 42))
        apps_used = HEALTHY_APPS_BY_SKU[sku]
        vip_flag = False
        tags = ""

        # 1..8: Departed employees (8 findings)
        if 1 <= idx <= 7:
            emp_status = "Departed"
            sku = ["Microsoft 365 E3", "Microsoft 365 E5", "Office 365 E3", "Microsoft 365 Business Premium"][idx % 4]
            last_signin = _d(45 + idx * 9)
            apps_used = HEALTHY_APPS_BY_SKU[sku]
            tags = "offboarded"
        elif idx == 8:
            emp_status = "Departed"
            sku = "Microsoft 365 E5"
            dept = "Finance"
            title = "Senior Treasury Manager"
            last_signin = _d(75)
            apps_used = "Outlook, Excel"
            tags = "legal-hold"

        # 9..16: Dormant >= 60 days (8 findings)
        elif 9 <= idx <= 15:
            emp_status = "Active"
            sku = ["Microsoft 365 E3", "Microsoft 365 Business Premium", "Office 365 E3", "Microsoft 365 E5"][idx % 4]
            last_signin = _d(66 + (idx - 9) * 8)
            apps_used = HEALTHY_APPS_BY_SKU[sku]
        elif idx == 16:
            # Explicit story example: CEO's Executive Assistant
            full_name = "Meera Deshmukh"
            email = "meera.deshmukh@meridiancloud.example"
            dept = "Executive"
            title = "CEO's Executive Assistant"
            mgr_name = "Arjun Malhotra (CEO)"
            mgr_email = "ceo@meridiancloud.example"
            sku = "Microsoft 365 E5"
            last_signin = _d(72)
            apps_used = "Outlook, Teams"
            vip_flag = True
            tags = "executive-office"

        # 17..24: Over-licensed email-only users (8 findings)
        elif 17 <= idx <= 23:
            emp_status = "Active"
            sku = ["Microsoft 365 E5", "Microsoft 365 E3", "Office 365 E3", "Microsoft 365 Business Premium"][idx % 4]
            last_signin = _d(rng.randint(1, 20))
            apps_used = "Outlook" if idx % 2 == 0 else "Exchange Online, Outlook"
        elif idx == 24:
            emp_status = "Active"
            dept = "Executive"
            title = "VP Corporate Strategy"
            sku = "Microsoft 365 E5"
            last_signin = _d(5)
            apps_used = "Outlook"
            vip_flag = True
            tags = "vip-leadership"

        # 25..26: Protected negative controls (0 findings)
        elif idx == 25:
            emp_status = "Parental Leave"
            sku = "Microsoft 365 E3"
            last_signin = _d(84)
            apps_used = "Outlook, Teams"
            tags = "hr-approved-leave"
        elif idx == 26:
            user_id = "svc-ci-deploy"
            full_name = "svc-ci-deploy"
            email = "svc-ci-deploy@meridiancloud.example"
            dept = "Engineering"
            title = "CI/CD Service Account"
            sku = "Microsoft 365 Business Basic"
            last_signin = "Never"
            apps_used = "Exchange Online"
            tags = "service-account"

        users_rows.append(
            {
                "user_id": user_id,
                "full_name": full_name,
                "email": email,
                "department": dept,
                "job_title": title,
                "employment_status": emp_status,
                "manager_name": mgr_name,
                "manager_email": mgr_email,
                "licence_sku": sku,
                "last_sign_in_date": last_signin,
                "apps_used": apps_used,
                "vip_flag": vip_flag,
                "tags": tags,
            }
        )

    # Build 30 deterministic Azure cloud resources (10 wasteful + 20 healthy/protected):
    # - 4 Idle Dev/Test/Staging VMs (avg_cpu < 5%, running 24/7)
    # - 1 Zombie abandoned Dev VM (avg_cpu = 0.8%, idle 62d -> 100% decommission)
    # - 1 Production DR/Standby VM (avg_cpu = 3.1%, max_cpu = 4.6% -> HIGH risk!)
    # - 3 Unattached Managed Disks (attached_to = "")
    # - 1 Unattached Static Public IP (attached_to = "")
    # - Plus 20 healthy resources (including 1 Burst Batch Prod VM with avg 3.9% / max 88.5%)
    cloud_rows: list[dict] = [
        # 10 wasteful items
        {
            "resource_id": "AZ-RES-001", "resource_name": "vm-dev-analytics-01",
            "resource_type": "Virtual Machine", "resource_group": "rg-analytics-dev",
            "environment": "dev", "owner_name": "Rohan Kulkarni",
            "owner_email": "rohan.kulkarni@meridiancloud.example", "sku": "Standard_D4s_v3",
            "avg_cpu_percent": 2.4, "max_cpu_percent": 7.8, "attached_to": "subnet-dev-01",
            "power_state": "Running", "days_idle": 28, "monthly_cost_inr": 14200.0, "tags": "analytics-sandbox",
        },
        {
            "resource_id": "AZ-RES-002", "resource_name": "vm-test-legacy-api",
            "resource_type": "Virtual Machine", "resource_group": "rg-qa-testing",
            "environment": "test", "owner_name": "Sneha Joshi",
            "owner_email": "sneha.joshi@meridiancloud.example", "sku": "Standard_D2s_v3",
            "avg_cpu_percent": 0.8, "max_cpu_percent": 1.9, "attached_to": "subnet-test-01",
            "power_state": "Running", "days_idle": 64, "monthly_cost_inr": 7600.0, "tags": "legacy-qa",
        },
        {
            "resource_id": "AZ-RES-003", "resource_name": "vm-staging-portal-02",
            "resource_type": "Virtual Machine", "resource_group": "rg-portal-staging",
            "environment": "staging", "owner_name": "Vikram Mehta",
            "owner_email": "vikram.mehta@meridiancloud.example", "sku": "Standard_B4ms",
            "avg_cpu_percent": 3.2, "max_cpu_percent": 11.4, "attached_to": "subnet-stg-01",
            "power_state": "Running", "days_idle": 19, "monthly_cost_inr": 11400.0, "tags": "web-staging",
        },
        {
            "resource_id": "AZ-RES-004", "resource_name": "vm-qa-loadgen-03",
            "resource_type": "Virtual Machine", "resource_group": "rg-qa-testing",
            "environment": "qa", "owner_name": "Sneha Joshi",
            "owner_email": "sneha.joshi@meridiancloud.example", "sku": "Standard_D4s_v3",
            "avg_cpu_percent": 1.9, "max_cpu_percent": 6.2, "attached_to": "subnet-qa-01",
            "power_state": "Running", "days_idle": 35, "monthly_cost_inr": 14200.0, "tags": "qa-perf",
        },
        {
            "resource_id": "AZ-RES-005", "resource_name": "vm-sandbox-ml-trial",
            "resource_type": "Virtual Machine", "resource_group": "rg-ai-sandbox",
            "environment": "sandbox", "owner_name": "Aditya Bose",
            "owner_email": "aditya.bose@meridiancloud.example", "sku": "Standard_E4s_v3",
            "avg_cpu_percent": 2.7, "max_cpu_percent": 9.1, "attached_to": "subnet-sbx-01",
            "power_state": "Running", "days_idle": 22, "monthly_cost_inr": 18500.0, "tags": "ml-experiment",
        },
        {
            "resource_id": "AZ-RES-006", "resource_name": "vm-prod-erp-standby",
            "resource_type": "Virtual Machine", "resource_group": "rg-core-prod",
            "environment": "prod", "owner_name": "Ankit Verma",
            "owner_email": "ankit.verma@meridiancloud.example", "sku": "Standard_E8s_v3",
            "avg_cpu_percent": 3.1, "max_cpu_percent": 4.9, "attached_to": "subnet-prod-01",
            "power_state": "Running", "days_idle": 30, "monthly_cost_inr": 36000.0, "tags": "dr-standby",
        },
        {
            "resource_id": "AZ-RES-007", "resource_name": "disk-orphaned-dev-01",
            "resource_type": "Managed Disk", "resource_group": "rg-analytics-dev",
            "environment": "dev", "owner_name": "Rohan Kulkarni",
            "owner_email": "rohan.kulkarni@meridiancloud.example", "sku": "Premium_SSD_P20",
            "avg_cpu_percent": 0.0, "max_cpu_percent": 0.0, "attached_to": "",
            "power_state": "Unattached", "days_idle": 52, "monthly_cost_inr": 5400.0, "tags": "old-vm-disk",
        },
        {
            "resource_id": "AZ-RES-008", "resource_name": "disk-unattached-stg-02",
            "resource_type": "Managed Disk", "resource_group": "rg-portal-staging",
            "environment": "staging", "owner_name": "Vikram Mehta",
            "owner_email": "vikram.mehta@meridiancloud.example", "sku": "Standard_SSD_E20",
            "avg_cpu_percent": 0.0, "max_cpu_percent": 0.0, "attached_to": "",
            "power_state": "Unattached", "days_idle": 41, "monthly_cost_inr": 3200.0, "tags": "stale-snapshot-disk",
        },
        {
            "resource_id": "AZ-RES-009", "resource_name": "disk-legacy-backup-03",
            "resource_type": "Managed Disk", "resource_group": "rg-qa-testing",
            "environment": "test", "owner_name": "Sneha Joshi",
            "owner_email": "sneha.joshi@meridiancloud.example", "sku": "Premium_SSD_P15",
            "avg_cpu_percent": 0.0, "max_cpu_percent": 0.0, "attached_to": "",
            "power_state": "Unattached", "days_idle": 78, "monthly_cost_inr": 2850.0, "tags": "abandoned",
        },
        {
            "resource_id": "AZ-RES-010", "resource_name": "pip-unused-dev-gateway",
            "resource_type": "Public IP", "resource_group": "rg-network-dev",
            "environment": "dev", "owner_name": "Deepak Nair",
            "owner_email": "deepak.nair@meridiancloud.example", "sku": "Standard_Static",
            "avg_cpu_percent": 0.0, "max_cpu_percent": 0.0, "attached_to": "",
            "power_state": "Unattached", "days_idle": 47, "monthly_cost_inr": 950.0, "tags": "unused-pip",
        },
    ]

    # Add 20 healthy cloud resources (including burst batch prod server & attached disks)
    healthy_specs = [
        ("AZ-RES-011", "vm-prod-payroll-batch", "Virtual Machine", "rg-fin-prod", "prod", "Rajesh Iyer", "rajesh.iyer@meridiancloud.example", "Standard_D8s_v3", 3.9, 88.5, "subnet-prod-fin", "Running", 0, 28500.0, "batch-payroll"),
        ("AZ-RES-012", "vm-prod-web-01", "Virtual Machine", "rg-core-prod", "prod", "Ankit Verma", "ankit.verma@meridiancloud.example", "Standard_D4s_v3", 46.2, 82.0, "subnet-prod-01", "Running", 0, 14800.0, "customer-facing"),
        ("AZ-RES-013", "vm-prod-web-02", "Virtual Machine", "rg-core-prod", "prod", "Ankit Verma", "ankit.verma@meridiancloud.example", "Standard_D4s_v3", 41.8, 79.3, "subnet-prod-01", "Running", 0, 14800.0, "customer-facing"),
        ("AZ-RES-014", "vm-prod-api-01", "Virtual Machine", "rg-core-prod", "prod", "Vikram Mehta", "vikram.mehta@meridiancloud.example", "Standard_D8s_v3", 54.0, 91.2, "subnet-prod-02", "Running", 0, 29400.0, "core-api"),
        ("AZ-RES-015", "vm-prod-auth-01", "Virtual Machine", "rg-sec-prod", "prod", "Suresh Rao", "suresh.rao@meridiancloud.example", "Standard_D4s_v3", 33.5, 67.0, "subnet-prod-sec", "Running", 0, 14800.0, "identity"),
        ("AZ-RES-016", "vm-prod-db-01", "Virtual Machine", "rg-data-prod", "prod", "Ankit Verma", "ankit.verma@meridiancloud.example", "Standard_E8s_v3", 61.4, 89.0, "subnet-prod-data", "Running", 0, 36000.0, "primary-db"),
        ("AZ-RES-017", "vm-prod-etl-01", "Virtual Machine", "rg-data-prod", "prod", "Rohan Kulkarni", "rohan.kulkarni@meridiancloud.example", "Standard_D4s_v3", 29.7, 74.1, "subnet-prod-data", "Running", 0, 14800.0, "etl"),
        ("AZ-RES-018", "vm-prod-search-01", "Virtual Machine", "rg-core-prod", "prod", "Vikram Mehta", "vikram.mehta@meridiancloud.example", "Standard_D4s_v3", 38.4, 65.5, "subnet-prod-01", "Running", 0, 14800.0, "search"),
        ("AZ-RES-019", "vm-dev-build-agent", "Virtual Machine", "rg-eng-dev", "dev", "Ankit Verma", "ankit.verma@meridiancloud.example", "Standard_D4s_v3", 24.5, 84.0, "subnet-dev-01", "Running", 0, 14200.0, "ci-runner"),
        ("AZ-RES-020", "vm-dev-k8s-node1", "Virtual Machine", "rg-eng-dev", "dev", "Aditya Bose", "aditya.bose@meridiancloud.example", "Standard_D4s_v3", 31.2, 62.0, "subnet-dev-02", "Running", 0, 14200.0, "aks-dev"),
        ("AZ-RES-021", "vm-dev-k8s-node2", "Virtual Machine", "rg-eng-dev", "dev", "Aditya Bose", "aditya.bose@meridiancloud.example", "Standard_D4s_v3", 28.9, 59.0, "subnet-dev-02", "Running", 0, 14200.0, "aks-dev"),
        ("AZ-RES-022", "vm-staging-api-01", "Virtual Machine", "rg-portal-staging", "staging", "Vikram Mehta", "vikram.mehta@meridiancloud.example", "Standard_B2ms", 16.4, 48.0, "subnet-stg-01", "Running", 0, 5800.0, "staging-api"),
        ("AZ-RES-023", "vm-prod-bi-cache", "Virtual Machine", "rg-data-prod", "prod", "Rajesh Iyer", "rajesh.iyer@meridiancloud.example", "Standard_E4s_v3", 44.0, 77.5, "subnet-prod-data", "Running", 0, 18500.0, "bi"),
        ("AZ-RES-024", "vm-dev-stopped-01", "Virtual Machine", "rg-eng-dev", "dev", "Sneha Joshi", "sneha.joshi@meridiancloud.example", "Standard_D2s_v3", 0.0, 0.0, "subnet-dev-01", "Deallocated", 15, 0.0, "already-stopped"),
        ("AZ-RES-025", "vm-qa-automation-01", "Virtual Machine", "rg-qa-testing", "qa", "Sneha Joshi", "sneha.joshi@meridiancloud.example", "Standard_B2ms", 19.3, 52.0, "subnet-qa-01", "Running", 0, 5800.0, "nightly-suite"),
        ("AZ-RES-026", "disk-prod-db-data", "Managed Disk", "rg-data-prod", "prod", "Ankit Verma", "ankit.verma@meridiancloud.example", "Premium_SSD_P30", 0.0, 0.0, "vm-prod-db-01", "Attached", 0, 9800.0, "prod-db"),
        ("AZ-RES-027", "disk-prod-web-os", "Managed Disk", "rg-core-prod", "prod", "Ankit Verma", "ankit.verma@meridiancloud.example", "Premium_SSD_P10", 0.0, 0.0, "vm-prod-web-01", "Attached", 0, 1950.0, "os-disk"),
        ("AZ-RES-028", "disk-prod-api-os", "Managed Disk", "rg-core-prod", "prod", "Vikram Mehta", "vikram.mehta@meridiancloud.example", "Premium_SSD_P10", 0.0, 0.0, "vm-prod-api-01", "Attached", 0, 1950.0, "os-disk"),
        ("AZ-RES-029", "pip-prod-appgw", "Public IP", "rg-core-prod", "prod", "Deepak Nair", "deepak.nair@meridiancloud.example", "Standard_Static", 0.0, 0.0, "appgw-prod-01", "Attached", 0, 950.0, "ingress"),
        ("AZ-RES-030", "app-prod-checkout", "App Service", "rg-core-prod", "prod", "Vikram Mehta", "vikram.mehta@meridiancloud.example", "PremiumV3_P1v3", 48.5, 81.0, "rg-core-prod", "Running", 0, 11200.0, "checkout-web"),
    ]
    for spec in healthy_specs:
        cloud_rows.append(
            {
                "resource_id": spec[0], "resource_name": spec[1], "resource_type": spec[2],
                "resource_group": spec[3], "environment": spec[4], "owner_name": spec[5],
                "owner_email": spec[6], "sku": spec[7], "avg_cpu_percent": spec[8],
                "max_cpu_percent": spec[9], "attached_to": spec[10], "power_state": spec[11],
                "days_idle": spec[12], "monthly_cost_inr": spec[13], "tags": spec[14],
            }
        )

    return pd.DataFrame(users_rows), pd.DataFrame(cloud_rows)


def generate_benchmark_datasets() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Create 30 labeled ground-truth rows (18 users + 12 resources) with realistic edge cases."""
    users = [
        # True waste users (12)
        ("BM-U01", "Asha Nair", "asha.nair@bm.example", "Sales", "Sales Executive", "Departed", "Nidhi Kapoor", "nidhi@bm.example", "Microsoft 365 E3", _d(45), "Outlook, Teams", False, "offboarded"),
        ("BM-U02", "Karan Malhotra", "karan.m@bm.example", "Engineering", "QA Engineer", "Departed", "Ankit Verma", "ankit@bm.example", "Microsoft 365 Business Premium", _d(62), "Outlook, Teams", False, ""),
        ("BM-U03", "Ritu Sharma", "ritu.s@bm.example", "Finance", "Finance Controller", "Departed", "Rajesh Iyer", "rajesh@bm.example", "Microsoft 365 E5", _d(90), "Outlook, Excel", False, "legal-hold"),
        ("BM-U04", "Mohit Jain", "mohit.j@bm.example", "Operations", "Ops Analyst", "Active", "Deepak Nair", "deepak@bm.example", "Microsoft 365 E3", _d(78), "Outlook, Teams", False, ""),
        ("BM-U05", "Nisha Patel", "nisha.p@bm.example", "Marketing", "Brand Associate", "Active", "Simran Gill", "simran@bm.example", "Office 365 E3", _d(110), "Outlook", False, ""),
        ("BM-U06", "Meera Deshmukh", "meera.d@bm.example", "Executive", "CEO's Executive Assistant", "Active", "CEO", "ceo@bm.example", "Microsoft 365 E5", _d(72), "Outlook, Teams", True, "executive-office"),
        ("BM-U07", "Tarun Gupta", "tarun.g@bm.example", "Sales", "Regional Lead", "Active", "Nidhi Kapoor", "nidhi@bm.example", "Microsoft 365 E5", _d(4), "Outlook", False, ""),
        ("BM-U08", "Divya Menon", "divya.m@bm.example", "HR", "HR Generalist", "Active", "Kavita Menon", "kavita@bm.example", "Microsoft 365 E3", _d(8), "Exchange Online", False, ""),
        ("BM-U09", "Sandeep Rao", "sandeep.r@bm.example", "Operations", "Logistics Lead", "Active", "Deepak Nair", "deepak@bm.example", "Office 365 E3", _d(12), "Outlook", False, ""),
        ("BM-U10", "Priya Verma", "priya.v@bm.example", "Finance", "AP Specialist", "Active", "Rajesh Iyer", "rajesh@bm.example", "Microsoft 365 Business Premium", _d(6), "Outlook", False, ""),
        ("BM-U11", "Amit Kulkarni", "amit.k@bm.example", "Legal", "General Counsel", "Active", "CEO", "ceo@bm.example", "Microsoft 365 E5", _d(3), "Outlook", True, "vip-legal"),
        # Realistic subtle miss (FN): user holds E5, uses Outlook + legacy internal viewer string
        ("BM-U12", "Gaurav Desai", "gaurav.d@bm.example", "Operations", "Field Inspector", "Active", "Deepak Nair", "deepak@bm.example", "Microsoft 365 E5", _d(5), "Outlook, Legacy-Viewer", False, ""),
        # Healthy / Non-waste users (6)
        ("BM-U13", "Sneha Iyer", "sneha.i@bm.example", "Engineering", "Backend Dev", "Active", "Ankit Verma", "ankit@bm.example", "Microsoft 365 E3", _d(15), "Outlook, Teams, SharePoint", False, ""),
        ("BM-U14", "Pooja Kapoor", "pooja.k@bm.example", "Marketing", "Designer", "Parental Leave", "Simran Gill", "simran@bm.example", "Microsoft 365 E3", _d(85), "Outlook, Teams", False, "hr-approved-leave"),
        ("BM-U15", "svc-erp-sync", "svc-erp-sync@bm.example", "IT", "Service Account", "Active", "Ankit Verma", "ankit@bm.example", "Microsoft 365 Business Basic", "Never", "Exchange Online", False, "service-account"),
        ("BM-U16", "Harish Bose", "harish.b@bm.example", "Sales", "SDR", "Active", "Nidhi Kapoor", "nidhi@bm.example", "Microsoft 365 E3", _d(55), "Outlook, Teams", False, ""),
        ("BM-U17", "Ananya Reddy", "ananya.r@bm.example", "Engineering", "Security Architect", "Active", "Ankit Verma", "ankit@bm.example", "Microsoft 365 E5", _d(2), "Outlook, Teams, Defender, Power BI", False, ""),
        # Realistic subtle false positive (FP): quarterly external auditor signs in every ~75 days intentionally
        ("BM-U18", "Ramesh Kulkarni", "ramesh.audit@bm.example", "Finance", "Quarterly External Auditor", "Active", "Rajesh Iyer", "rajesh@bm.example", "Microsoft 365 Business Basic", _d(74), "Outlook, SharePoint", False, "quarterly-contractor"),
    ]

    users_df = pd.DataFrame(
        users,
        columns=[
            "user_id", "full_name", "email", "department", "job_title",
            "employment_status", "manager_name", "manager_email",
            "licence_sku", "last_sign_in_date", "apps_used", "vip_flag", "tags",
        ],
    )

    resources = [
        # True waste cloud resources (8)
        ("BM-C01", "vm-dev-unused-01", "Virtual Machine", "rg-dev", "dev", "Rohan K", "rohan@bm.example", "Standard_D4s_v3", 1.1, 2.3, "subnet-dev", "Running", 55, 14200.0, "abandoned"),
        ("BM-C02", "vm-test-runner-02", "Virtual Machine", "rg-test", "test", "Sneha J", "sneha@bm.example", "Standard_D2s_v3", 3.4, 12.0, "subnet-test", "Running", 20, 7600.0, "24x7-test"),
        ("BM-C03", "vm-staging-web-03", "Virtual Machine", "rg-stg", "staging", "Vikram M", "vikram@bm.example", "Standard_B4ms", 4.1, 14.5, "subnet-stg", "Running", 18, 11400.0, ""),
        ("BM-C04", "vm-prod-dr-node", "Virtual Machine", "rg-prod", "prod", "Ankit V", "ankit@bm.example", "Standard_E8s_v3", 2.8, 4.5, "subnet-prod", "Running", 30, 36000.0, "dr-standby"),
        ("BM-C05", "disk-orphan-dev-01", "Managed Disk", "rg-dev", "dev", "Rohan K", "rohan@bm.example", "Premium_SSD_P20", 0.0, 0.0, "", "Unattached", 48, 5400.0, ""),
        ("BM-C06", "disk-orphan-prod-02", "Managed Disk", "rg-prod", "prod", "Ankit V", "ankit@bm.example", "Premium_SSD_P20", 0.0, 0.0, "", "Unattached", 25, 5400.0, "needs-snapshot"),
        ("BM-C07", "pip-orphan-dev-01", "Public IP", "rg-net", "dev", "Deepak N", "deepak@bm.example", "Standard_Static", 0.0, 0.0, "", "Unattached", 40, 950.0, ""),
        ("BM-C08", "app-dev-preview", "App Service", "rg-dev", "dev", "Vikram M", "vikram@bm.example", "Standard_S2", 1.8, 6.0, "rg-dev", "Running", 30, 8000.0, ""),
        # Healthy cloud resources (4)
        ("BM-C09", "vm-prod-batch-01", "Virtual Machine", "rg-prod", "prod", "Rajesh I", "rajesh@bm.example", "Standard_D8s_v3", 3.8, 86.0, "subnet-prod", "Running", 0, 28500.0, "batch-payroll"),
        ("BM-C10", "vm-prod-core-01", "Virtual Machine", "rg-prod", "prod", "Ankit V", "ankit@bm.example", "Standard_D4s_v3", 48.0, 79.0, "subnet-prod", "Running", 0, 14800.0, "core"),
        ("BM-C11", "disk-prod-attached", "Managed Disk", "rg-prod", "prod", "Ankit V", "ankit@bm.example", "Premium_SSD_P30", 0.0, 0.0, "vm-prod-core-01", "Attached", 0, 9800.0, ""),
        ("BM-C12", "vm-dev-deallocated", "Virtual Machine", "rg-dev", "dev", "Sneha J", "sneha@bm.example", "Standard_D2s_v3", 0.0, 0.0, "subnet-dev", "Deallocated", 20, 0.0, ""),
    ]

    cloud_df = pd.DataFrame(
        resources,
        columns=[
            "resource_id", "resource_name", "resource_type", "resource_group",
            "environment", "owner_name", "owner_email", "sku",
            "avg_cpu_percent", "max_cpu_percent", "attached_to",
            "power_state", "days_idle", "monthly_cost_inr", "tags",
        ],
    )

    # Exact 30-row Ground Truth table matching BM-U01..BM-U18 and BM-C01..BM-C12
    gt_rows = [
        ("BM-U01", "Asha Nair", "user_licence", True, "licence_departed", "LOW", 2990.0, "Departed employee still paying E3"),
        ("BM-U02", "Karan Malhotra", "user_licence", True, "licence_departed", "LOW", 1830.0, "Departed employee still paying Business Premium"),
        ("BM-U03", "Ritu Sharma", "user_licence", True, "licence_departed", "HIGH", 4750.0, "Departed employee on Legal Hold -> HIGH risk"),
        ("BM-U04", "Mohit Jain", "user_licence", True, "licence_dormant", "MEDIUM", 2990.0, "Active employee dormant 78 days"),
        ("BM-U05", "Nisha Patel", "user_licence", True, "licence_dormant", "LOW", 1910.0, "Active employee dormant 110 days (>90d -> LOW)"),
        ("BM-U06", "Meera Deshmukh", "user_licence", True, "licence_dormant", "HIGH", 4750.0, "CEO's Executive Assistant -> Policy requires HIGH risk"),
        ("BM-U07", "Tarun Gupta", "user_licence", True, "licence_overlicensed", "MEDIUM", 4420.0, "E5 downgraded to Exchange Online Plan 1 (4750-330)"),
        ("BM-U08", "Divya Menon", "user_licence", True, "licence_overlicensed", "MEDIUM", 2660.0, "E3 downgraded to Exchange Online Plan 1 (2990-330)"),
        ("BM-U09", "Sandeep Rao", "user_licence", True, "licence_overlicensed", "MEDIUM", 1580.0, "O365 E3 downgraded to Exchange Online Plan 1 (1910-330)"),
        ("BM-U10", "Priya Verma", "user_licence", True, "licence_overlicensed", "MEDIUM", 1330.0, "Business Premium downgraded to Business Basic (1830-500)"),
        ("BM-U11", "Amit Kulkarni", "user_licence", True, "licence_overlicensed", "HIGH", 4420.0, "VIP General Counsel on E5 email-only -> HIGH risk"),
        ("BM-U12", "Gaurav Desai", "user_licence", True, "licence_overlicensed", "MEDIUM", 4420.0, "Edge case: E5 user with custom unrecognized 'Legacy-Viewer' string"),
        ("BM-U13", "Sneha Iyer", "user_licence", False, "none", "NONE", 0.0, "Healthy active E3 collaboration user"),
        ("BM-U14", "Pooja Kapoor", "user_licence", False, "none", "NONE", 0.0, "Protected Parental Leave user (policy guard)"),
        ("BM-U15", "svc-erp-sync", "user_licence", False, "none", "NONE", 0.0, "Protected non-interactive service account"),
        ("BM-U16", "Harish Bose", "user_licence", False, "none", "NONE", 0.0, "Healthy active user at 55d (<60d threshold)"),
        ("BM-U17", "Ananya Reddy", "user_licence", False, "none", "NONE", 0.0, "Healthy E5 Security Architect using Defender + Power BI"),
        ("BM-U18", "Ramesh Kulkarni", "user_licence", False, "none", "NONE", 0.0, "Edge case: Quarterly external auditor signs in every ~75 days"),
        ("BM-C01", "vm-dev-unused-01", "cloud_resource", True, "cloud_idle_vm", "LOW", 14200.0, "Abandoned dev zombie VM (<1.5% CPU, >=45d idle)"),
        ("BM-C02", "vm-test-runner-02", "cloud_resource", True, "cloud_idle_vm", "MEDIUM", 4940.0, "24/7 test VM <5% CPU -> 65% auto-shutdown saving"),
        ("BM-C03", "vm-staging-web-03", "cloud_resource", True, "cloud_idle_vm", "MEDIUM", 7410.0, "24/7 staging VM <5% CPU -> 65% auto-shutdown saving"),
        ("BM-C04", "vm-prod-dr-node", "cloud_resource", True, "cloud_idle_vm", "HIGH", 18000.0, "Prod DR standby VM -> HIGH risk, 50% right-size est."),
        ("BM-C05", "disk-orphan-dev-01", "cloud_resource", True, "cloud_orphaned_disk", "LOW", 5400.0, "Unattached dev managed disk -> 100% saving"),
        ("BM-C06", "disk-orphan-prod-02", "cloud_resource", True, "cloud_orphaned_disk", "MEDIUM", 5400.0, "Unattached prod disk -> snapshot required (MEDIUM)"),
        ("BM-C07", "pip-orphan-dev-01", "cloud_resource", True, "cloud_unattached_ip", "LOW", 950.0, "Unattached static Public IP -> Quick Win"),
        ("BM-C08", "app-dev-preview", "cloud_resource", True, "cloud_idle_app_service", "MEDIUM", 4800.0, "Idle dev App Service (<5% CPU -> 60% saving)"),
        ("BM-C09", "vm-prod-batch-01", "cloud_resource", False, "none", "NONE", 0.0, "Protected burst batch VM (avg 3.8% but peak 86%)"),
        ("BM-C10", "vm-prod-core-01", "cloud_resource", False, "none", "NONE", 0.0, "Healthy production core VM (48% avg CPU)"),
        ("BM-C11", "disk-prod-attached", "cloud_resource", False, "none", "NONE", 0.0, "Healthy attached production OS/data disk"),
        ("BM-C12", "vm-dev-deallocated", "cloud_resource", False, "none", "NONE", 0.0, "Already deallocated dev VM (₹0 cost)"),
    ]

    gt_df = pd.DataFrame(
        gt_rows,
        columns=[
            "entity_id", "entity_name", "entity_type", "expected_is_waste",
            "expected_category", "expected_risk", "expected_saving_inr", "notes",
        ],
    )

    return users_df, cloud_df, gt_df


def write_all_datasets() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    demo_users, demo_cloud = generate_demo_datasets()
    bm_users, bm_cloud, bm_gt = generate_benchmark_datasets()

    demo_users.to_csv(DATA_DIR / "sample_users_licences.csv", index=False)
    demo_cloud.to_csv(DATA_DIR / "sample_cloud_resources.csv", index=False)
    bm_users.to_csv(DATA_DIR / "benchmark_users.csv", index=False)
    bm_cloud.to_csv(DATA_DIR / "benchmark_resources.csv", index=False)
    bm_gt.to_csv(DATA_DIR / "benchmark_ground_truth.csv", index=False)

    print(f"Generated {len(demo_users)} demo users -> {DATA_DIR / 'sample_users_licences.csv'}")
    print(f"Generated {len(demo_cloud)} demo cloud resources -> {DATA_DIR / 'sample_cloud_resources.csv'}")
    print(f"Generated {len(bm_gt)} benchmark rows -> {DATA_DIR / 'benchmark_ground_truth.csv'}")


if __name__ == "__main__":
    write_all_datasets()
