# Approval Tiers, Remediation Waves & Escalation Matrix

## 1. Wave-Based Project Execution Plan
To deliver rapid, low-risk savings while protecting critical business operations, all approved waste findings are organized into three execution waves:
- **Wave 1 — Quick Wins (LOW Risk, 3-Day SLA)**: Departed employee licences (non-legal-hold), unattached non-prod disks, unattached public IPs, and abandoned dev/test servers idle 45+ days.
- **Wave 2 — Optimization & Right-Sizing (MEDIUM Risk, 7-Day SLA)**: Dormant active staff licences (60+ days no sign-in), email-only E3/E5 licence downgrades for standard users, and 24/7 dev/test VMs needing auto-shutdown schedules.
- **Wave 3 — Sensitive & Policy-Gated Review (HIGH Risk, 14-Day SLA)**: Executive/VIP/CEO Assistant accounts, Legal Hold flagged accounts, Production (`prod`) standby/low-CPU servers, and E5 Security/Compliance users.

## 2. Financial & Organizational Approval Authority
- **Tier 1 (Savings <= ₹10,000/month, LOW/MEDIUM Risk)**: IT Operations Manager or FinOps Lead may approve after owner notification.
- **Tier 2 (Savings ₹10,001 – ₹25,000/month, or any Production resource)**: Requires **Resource Owner confirmation** plus **Infrastructure / IT Director approval**.
- **Tier 3 (Savings > ₹25,000/month, or Executive/VIP/Legal Hold items)**: Requires **VP / Finance Controller** and **Department Head** sign-off before execution.

## 3. Owner Communication Protocol
- Every remediation action requiring confirmation must generate a polite, clear, plain-English email to the named owner or direct manager stating:
  1. The exact resource or licence SKU and observed usage metric (e.g., last sign-in date or 30-day CPU %).
  2. The estimated monthly saving in INR (`₹`).
  3. The proposed action and response deadline per Wave SLA.
  4. An explicit opt-out path if the resource is still required for business continuity or DR.
