# Cloud FinOps & Azure Infrastructure Optimization Policy

## 1. Idle & Underutilized Virtual Machines (CPU < 5%)
- Azure Virtual Machines with average CPU utilization below **5%** over a 30-day window are flagged for right-sizing or scheduled shutdown.
- **Burst Workload Guard**: If a VM has `avg_cpu_percent < 5%` BUT `max_cpu_percent >= 50%`, it is likely a scheduled batch, payroll, or burst workload. Do NOT flag it as idle waste automatically; treat as active burst capacity unless sustained idle telemetry is confirmed.

## 2. Environment-Based Risk: Production vs. Non-Production
- **Dev, Test, QA, Staging, and Sandbox VMs** running 24/7 with `< 5%` average CPU should implement overnight and weekend auto-shutdown schedules (saving ~65% compute cost, **LOW** or **MEDIUM risk**) or full deallocation if idle for 45+ days with `< 1.5%` CPU (**LOW risk**).
- **Production (`prod`) VMs** below 5% CPU—including Disaster Recovery (`DR`), `Standby`, or `Failover` nodes—MUST NEVER be deleted or auto-stopped without explicit sign-off from the **Application Owner** and **Infrastructure Lead**. Classify all production compute findings as **HIGH risk** ("Verify failover/DR role before right-sizing").

## 3. Orphaned Storage & Unattached Network Resources
- **Unattached Managed Disks** (`attached_to` empty or `Unattached`) incur continuous storage charges with zero compute usage.
- Before deleting any orphaned disk, FinOps policy requires taking a final cold snapshot for 30-day retention if the disk belongs to `staging` or `prod`.
- Unattached `dev`/`test` disks and unattached `Static Public IP` addresses with no associated NIC/Load Balancer are **LOW risk (Quick Wins)** for cleanup after owner confirmation.

## 4. Zero-Destruction Safety Rule
- CloudSaver and automated FinOps agents are strictly **recommendation and orchestration systems**.
- No agent may directly delete a VM, detach a disk, release an IP, or strip an M365 licence without an explicit recorded **Human Approval** decision.
