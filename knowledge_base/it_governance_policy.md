# IT Governance & Software Asset Management Policy

## 1. Departed Employees & Offboarding Grace Period
- Employees marked `Departed`, `Terminated`, or `Offboarded` in HR must have paid Microsoft 365 licences reclaimed promptly after offboarding.
- Standard departed employees past a 7-day mailbox transition window are classified as **LOW risk (Quick Win)** for licence revocation, provided mailbox data has been archived or forwarded per HR offboarding checklist.
- Any departed user with an active `Legal Hold` or `Compliance Hold` tag MUST NOT be deleted or stripped of Exchange/Purview hold licences; escalate to Legal & Compliance (**HIGH risk**).

## 2. Executive, VIP & Special Role Protection
- Never remove or downgrade licences for C-Suite Executives (`CEO`, `CFO`, `CTO`, `COO`, `CHRO`), Board Members, Vice Presidents (`VP`), or **Executive Assistants** (e.g., `CEO's Assistant`, `Executive Assistant`) without explicit written sign-off from the executive or IT Director.
- Even if an executive or executive assistant shows 60+ days without interactive sign-in (for example, using delegated access or travel coverage), classify the finding as **HIGH risk** and require manual verification ("Check first, this is an executive/VIP account").

## 3. Approved Leave, Sabbatical & Parental Leave
- Employees currently on `Parental Leave`, `Medical Leave`, `Sabbatical`, or `Approved Leave` retain their Microsoft 365 licences during the leave period.
- Do not recommend revocation for accounts on approved leave; exclude them from automated reclamation queues or place on administrative hold until return-to-work date.

## 4. Inactive Accounts & Service Accounts
- Standard active employees with **no sign-in for 60 days or more** should be reviewed with their direct manager or resource owner before licence removal (**MEDIUM risk**, or **LOW risk** if >90 days and non-critical role).
- Non-interactive service accounts (prefixed `svc-` or tagged `service-account`) authenticate via API tokens/OAuth apps and often lack interactive `last_sign_in_date` telemetry; never flag service accounts as dormant solely from missing interactive sign-in.

## 5. Right-Sizing Over-Licensed Users
- Users holding `Microsoft 365 E5`, `Microsoft 365 E3`, `Office 365 E3`, or `Business Premium` whose observed 60-day application telemetry shows only email (`Outlook` / `Exchange Online`) should be candidates for downgrade to `Exchange Online Plan 1` or `Microsoft 365 Business Basic` (**MEDIUM risk** pending owner confirmation, or **HIGH risk** for Security/Legal/Executive roles that rely on E5 Defender/Purview features silently).
