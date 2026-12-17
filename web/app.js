(() => {
"use strict";

const CATEGORY_LABELS = {
  licence_departed: "Departed Staff Licences",
  licence_dormant: "Dormant Licences (60d+)",
  licence_overlicensed: "Over-Licensed (Email-Only)",
  cloud_idle_vm: "Idle Cloud VMs (<5% CPU)",
  cloud_orphaned_disk: "Orphaned Managed Disks",
  cloud_unattached_ip: "Unattached Public IPs",
  cloud_idle_app_service: "Idle App Services",
};

const DONUT_PALETTE = [
  "#1b4dff",
  "#0f766e",
  "#0d7a4b",
  "#b45309",
  "#6366f1",
  "#0284c7",
  "#dc2626",
  "#64748b",
];

const state = {
  view: "overview",
  run: null,
  runsList: [],
  benchmark: null,
  dataMode: "sample",
  selectedFindingId: null,
  filters: {
    risk: "ALL",
    domain: "ALL",
    category: "ALL",
    search: "",
  },
  approvalWave: "ALL",
  decisions: {}, // plan_item_id -> { approved: boolean, note: string }
  benchmarkFilter: "ALL", // ALL | TP | TN | FP | FN
  isScanning: false,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatInr(amount) {
  const num = Number(amount) || 0;
  const sign = num < 0 ? "-" : "";
  const rounded = Math.round(Math.abs(num));
  const s = String(rounded);
  if (s.length <= 3) return `${sign}₹${s}`;
  const last3 = s.slice(-3);
  let rest = s.slice(0, -3);
  const groups = [];
  while (rest.length > 2) {
    groups.unshift(rest.slice(-2));
    rest = rest.slice(0, -2);
  }
  if (rest) groups.unshift(rest);
  return `${sign}₹${groups.join(",")},${last3}`;
}

function animateValue(el, targetAmount, suffix = "") {
  if (!el) return;
  const prev = Number(el.dataset.val || 0);
  const next = Number(targetAmount) || 0;
  el.dataset.val = String(next);
  if (prev === next) {
    el.textContent = `${formatInr(next)}${suffix}`;
    return;
  }
  const start = performance.now();
  const dur = 380;
  function tick(now) {
    const t = Math.min(1, (now - start) / dur);
    const eased = 1 - Math.pow(1 - t, 3);
    const curr = prev + (next - prev) * eased;
    el.textContent = `${formatInr(curr)}${suffix}`;
    if (t < 1) requestAnimationFrame(tick);
    else el.textContent = `${formatInr(next)}${suffix}`;
  }
  requestAnimationFrame(tick);
}

function showToast(msg, isError = false) {
  const stack = $("#toastStack");
  const node = document.createElement("div");
  node.className = `toast${isError ? " is-error" : ""}`;
  node.textContent = msg;
  stack.appendChild(node);
  setTimeout(() => {
    node.style.opacity = "0";
    node.style.transition = "opacity 0.2s ease";
    setTimeout(() => node.remove(), 220);
  }, 3600);
}

async function apiJson(url, opts = {}) {
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

// --------------------------------------------------------------------------
// Tooltip Helpers
// --------------------------------------------------------------------------
const tooltipEl = $("#chartTooltip");

function showTooltip(evt, html) {
  tooltipEl.innerHTML = html;
  tooltipEl.hidden = false;
  moveTooltip(evt);
}

function moveTooltip(evt) {
  if (tooltipEl.hidden) return;
  const pad = 14;
  let x = evt.clientX + pad;
  let y = evt.clientY + pad;
  const rect = tooltipEl.getBoundingClientRect();
  if (x + rect.width > window.innerWidth - 10) x = evt.clientX - rect.width - pad;
  if (y + rect.height > window.innerHeight - 10) y = evt.clientY - rect.height - pad;
  tooltipEl.style.left = `${x}px`;
  tooltipEl.style.top = `${y}px`;
}

function hideTooltip() {
  tooltipEl.hidden = true;
}

// --------------------------------------------------------------------------
// Theme & Navigation
// --------------------------------------------------------------------------
function initTheme() {
  const saved = localStorage.getItem("cloudsaver_theme") || "paper";
  document.documentElement.setAttribute("data-theme", saved);
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "paper";
  const next = current === "paper" ? "carbon" : "paper";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("cloudsaver_theme", next);
}

function switchView(viewName) {
  state.view = viewName;
  $$(".view-tab").forEach((btn) => {
    const active = btn.dataset.view === viewName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  $$(".view-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `view-${viewName}`);
  });
  if (viewName === "benchmark" && !state.benchmark) {
    loadBenchmark();
  }
}

// --------------------------------------------------------------------------
// Run Synchronization & Header / Hero Telemetry
// --------------------------------------------------------------------------
function applyRunData(payload, resetDecisions = true) {
  state.run = payload;
  const findings = payload.findings || [];
  const planItems = payload.plan_items || [];

  if (resetDecisions) {
    const nextDec = {};
    for (const item of planItems) {
      nextDec[item.plan_item_id] = {
        approved: item.approval_status === "APPROVED",
        note: item.decision_note || "",
      };
    }
    state.decisions = nextDec;
  }

  if (!state.selectedFindingId || !findings.some((f) => f.finding_id === state.selectedFindingId)) {
    state.selectedFindingId = findings[0]?.finding_id || null;
  }

  populateCategoryFilter(findings);
  renderHeaderAndHero();
  renderOverviewCharts();
  renderFindingsView();
  renderApprovalView();
  renderExecutionView();
}

function renderHeaderAndHero() {
  const run = state.run;
  const summary = run?.summary;
  const ledger = run?.ledger || { planned: 0, approved: 0, achieved: 0 };
  const planItems = run?.plan_items || [];
  const tasks = run?.tasks || [];

  $("#headerRunId").textContent = run ? run.run_id : "NO ACTIVE RUN";
  $("#refDateMeta").textContent = `REF: ${summary?.reference_date || $("#refDateInput").value}`;

  const badge = $("#runStatusBadge");
  const gateBadge = $("#navGateBadge");
  if (!run) {
    badge.textContent = "READY";
    badge.className = "status-pill status-idle";
    gateBadge.textContent = "IDLE";
    gateBadge.className = "tab-badge badge-idle";
  } else if (run.is_interrupted) {
    badge.textContent = "AWAITING APPROVAL";
    badge.className = "status-pill status-paused";
    gateBadge.textContent = "PAUSED";
    gateBadge.className = "tab-badge badge-paused";
  } else {
    badge.textContent = run.run_status || "EXECUTED";
    badge.className = "status-pill status-done";
    gateBadge.textContent = "DONE";
    gateBadge.className = "tab-badge badge-done";
  }

  // Pipeline 6-node stepper
  const nodes = $$(".pipe-node");
  const achieved = ledger.achieved || 0;
  const executed = tasks.length > 0 || !run?.is_interrupted;
  nodes.forEach((n) => n.classList.remove("is-done", "is-active"));
  if (run) {
    const doneSteps = ["analyze", "rag", "plan"];
    if (run.is_interrupted) {
      doneSteps.forEach((s) => $(`.pipe-node[data-step="${s}"]`)?.classList.add("is-done"));
      $(`.pipe-node[data-step="gate"]`)?.classList.add("is-active");
    } else {
      doneSteps.push("gate");
      if (executed) doneSteps.push("dispatch");
      if (achieved > 0) doneSteps.push("ledger");
      doneSteps.forEach((s) => $(`.pipe-node[data-step="${s}"]`)?.classList.add("is-done"));
      if (executed && achieved === 0) {
        $(`.pipe-node[data-step="ledger"]`)?.classList.add("is-active");
      }
    }
  }

  // Hero KPIs
  const plannedMo = ledger.planned || 0;
  const approvedMo = ledger.approved || 0;
  const achievedMo = ledger.achieved || 0;
  const unapprovedMo = Math.max(0, plannedMo - Math.max(approvedMo, achievedMo));
  const approvedPendingMo = Math.max(0, approvedMo - achievedMo);

  animateValue($("#heroPlannedMonthly"), plannedMo);
  $("#heroPlannedAnnual").textContent = `${formatInr(plannedMo * 12)}/yr`;
  $("#heroWastePct").textContent = `${(summary?.potential_waste_pct || 0).toFixed(1)}%`;

  if (plannedMo > 0) {
    const pctAch = (achievedMo / plannedMo) * 100;
    const pctApp = (approvedPendingMo / plannedMo) * 100;
    const pctPend = Math.max(0, 100 - pctAch - pctApp);
    $("#barAchieved").style.width = `${pctAch.toFixed(1)}%`;
    $("#barApproved").style.width = `${pctApp.toFixed(1)}%`;
    $("#barPending").style.width = `${pctPend.toFixed(1)}%`;
    $("#realizationPctText").textContent = `${Math.round(pctAch)}% ACHIEVED OF PLANNED`;
  } else {
    $("#barAchieved").style.width = "0%";
    $("#barApproved").style.width = "0%";
    $("#barPending").style.width = "0%";
    $("#realizationPctText").textContent = "0% ACHIEVED OF PLANNED";
  }

  $("#legAchieved").textContent = formatInr(achievedMo);
  $("#legApproved").textContent = formatInr(approvedPendingMo);
  $("#legPending").textContent = formatInr(unapprovedMo);

  animateValue($("#kpiTotalSpend"), summary?.total_monthly_spend_inr || 0);
  $("#kpiScopeMeta").textContent = `${summary?.total_users_scanned || 0} M365 users · ${summary?.total_cloud_resources_scanned || 0} Azure resources`;

  $("#kpiFindingsCount").textContent = `${summary?.total_findings || 0} items`;
  $("#kpiFindingsSplit").textContent = `${summary?.licence_findings_count || 0} licences · ${summary?.cloud_findings_count || 0} cloud resources`;

  const approvedCount = planItems.filter((p) => p.approval_status === "APPROVED").length;
  animateValue($("#kpiApprovedSaving"), approvedMo, "/mo");
  $("#kpiApprovedCount").textContent = `${approvedCount} of ${planItems.length} plan items approved`;

  const completedTasks = tasks.filter((t) => t.status === "COMPLETED").length;
  animateValue($("#kpiAchievedSaving"), achievedMo, "/mo");
  $("#kpiCompletedTasks").textContent = `${completedTasks} remediation tasks completed`;

  $("#navFindingsBadge").textContent = String(summary?.total_findings || 0);
  $("#navTasksBadge").textContent = String(tasks.length);
}

// --------------------------------------------------------------------------
// View 1: Custom Interactive SVG Charts
// --------------------------------------------------------------------------
function renderOverviewCharts() {
  const run = state.run;
  if (!run || !run.findings?.length) {
    ["#chartPipeline", "#chartCategories", "#chartWaves", "#chartDonut"].forEach((id) => {
      $(id).innerHTML = `<div class="empty-dossier">Run an audit scan to generate analytics.</div>`;
    });
    return;
  }
  renderPipelineChart(run);
  renderCategoryChart(run.findings);
  renderWavesChart(run.plan_items);
  renderDonutChart(run.findings);
}

function renderPipelineChart(run) {
  const ledger = run.ledger || { planned: 0, approved: 0, achieved: 0 };
  const executedSum = (run.tasks || []).reduce((acc, t) => acc + t.estimated_monthly_saving_inr, 0);
  const stages = [
    { label: "1. Planned Waste", val: ledger.planned, color: "#1b4dff" },
    { label: "2. Human Approved", val: ledger.approved, color: "#6366f1" },
    { label: "3. Actions Dispatched", val: executedSum, color: "#d97706" },
    { label: "4. Achieved Saved", val: ledger.achieved, color: "#0d7a4b" },
  ];
  const maxVal = Math.max(1, ...stages.map((s) => s.val));
  const W = 540;
  const H = 248;
  const padL = 148;
  const padR = 96;
  const barW = W - padL - padR;

  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Monthly savings pipeline">`;
  [0, 0.25, 0.5, 0.75, 1].forEach((f) => {
    const x = padL + barW * f;
    svg += `<line x1="${x}" y1="12" x2="${x}" y2="${H - 18}" stroke="var(--border)" stroke-dasharray="${f === 0 ? "none" : "2 3"}" />`;
  });

  stages.forEach((st, i) => {
    const y = 22 + i * 54;
    const w = Math.max(st.val > 0 ? 4 : 0, (st.val / maxVal) * barW);
    const pct = maxVal > 0 ? Math.round((st.val / maxVal) * 100) : 0;
    svg += `
        <g class="chart-bar-interactive" data-tip="${esc(st.label)}: ${esc(formatInr(st.val))}/mo (${pct}% of planned)">
          <text x="${padL - 10}" y="${y + 20}" text-anchor="end" fill="var(--ink-secondary)" font-family="var(--font-sans)" font-size="12" font-weight="600">${esc(st.label)}</text>
          <rect x="${padL}" y="${y + 4}" width="${barW}" height="24" rx="2" fill="var(--bg-recessed)" />
          <rect x="${padL}" y="${y + 4}" width="${w}" height="24" rx="2" fill="${st.color}" />
          <text x="${padL + w + 8}" y="${y + 20}" fill="var(--ink-primary)" font-family="var(--font-mono)" font-size="12" font-weight="600">${esc(formatInr(st.val))}</text>
        </g>
      `;
  });
  svg += `</svg>`;
  const host = $("#chartPipeline");
  host.innerHTML = svg;
  bindSvgTooltips(host);
}

function renderCategoryChart(findings) {
  const grouped = new Map();
  for (const f of findings) {
    const entry = grouped.get(f.category) || {
      category: f.category,
      label: CATEGORY_LABELS[f.category] || f.category,
      domain: f.entity_type,
      sum: 0,
      count: 0,
    };
    entry.sum += f.estimated_monthly_saving_inr;
    entry.count += 1;
    grouped.set(f.category, entry);
  }
  const rows = Array.from(grouped.values()).sort((a, b) => b.sum - a.sum);
  const maxVal = Math.max(1, ...rows.map((r) => r.sum));
  const W = 540;
  const rowH = 34;
  const H = Math.max(210, rows.length * rowH + 24);
  const padL = 168;
  const padR = 92;
  const barW = W - padL - padR;

  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Waste by detection rule">`;
  rows.forEach((r, i) => {
    const y = 14 + i * rowH;
    const w = Math.max(4, (r.sum / maxVal) * barW);
    const color = r.domain === "user_licence" ? "var(--cobalt)" : "var(--teal)";
    svg += `
        <g class="chart-bar-interactive" data-cat="${esc(r.category)}" data-tip="${esc(r.label)} · ${r.count} items · ${esc(formatInr(r.sum))}/mo (click to inspect)">
          <text x="${padL - 10}" y="${y + 15}" text-anchor="end" fill="var(--ink-secondary)" font-family="var(--font-sans)" font-size="11.5" font-weight="500">${esc(r.label)}</text>
          <rect x="${padL}" y="${y + 2}" width="${barW}" height="18" rx="2" fill="var(--bg-recessed)" />
          <rect x="${padL}" y="${y + 2}" width="${w}" height="18" rx="2" fill="${color}" />
          <text x="${padL + w + 8}" y="${y + 15}" fill="var(--ink-primary)" font-family="var(--font-mono)" font-size="11.5" font-weight="600">${esc(formatInr(r.sum))}</text>
        </g>
      `;
  });
  svg += `</svg>`;
  const host = $("#chartCategories");
  host.innerHTML = svg;
  bindSvgTooltips(host);
  host.querySelectorAll("[data-cat]").forEach((el) => {
    el.addEventListener("click", () => {
      state.filters.category = el.dataset.cat;
      $("#categoryFilterSelect").value = el.dataset.cat;
      renderFindingsView();
      switchView("findings");
    });
  });
}

function renderWavesChart(planItems) {
  const waves = [1, 2, 3].map((num) => {
    const items = planItems.filter((p) => p.wave_number === num);
    const low = items.filter((p) => p.risk_level === "LOW").reduce((a, p) => a + p.estimated_monthly_saving_inr, 0);
    const med = items.filter((p) => p.risk_level === "MEDIUM").reduce((a, p) => a + p.estimated_monthly_saving_inr, 0);
    const high = items.filter((p) => p.risk_level === "HIGH").reduce((a, p) => a + p.estimated_monthly_saving_inr, 0);
    return {
      num,
      label: num === 1 ? "Wave 1 · Quick Wins (3d)" : num === 2 ? "Wave 2 · Right-Sizing (7d)" : "Wave 3 · Policy-Gated (14d)",
      count: items.length,
      low,
      med,
      high,
      total: low + med + high,
    };
  });
  const maxVal = Math.max(1, ...waves.map((w) => w.total));
  const W = 540;
  const H = 232;
  const padL = 175;
  const padR = 122;
  const barW = W - padL - padR;

  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="3-Wave execution plan">`;
  waves.forEach((wv, i) => {
    const y = 26 + i * 64;
    let cursor = padL;
    const segs = [
      { val: wv.low, color: "var(--emerald)", risk: "LOW" },
      { val: wv.med, color: "var(--amber)", risk: "MEDIUM" },
      { val: wv.high, color: "var(--crimson)", risk: "HIGH" },
    ];
    svg += `<g class="chart-bar-interactive" data-wave="${wv.num}" data-tip="${esc(wv.label)} · ${wv.count} items · ${esc(formatInr(wv.total))}/mo (click to review)">`;
    svg += `<text x="${padL - 10}" y="${y + 18}" text-anchor="end" fill="var(--ink-secondary)" font-family="var(--font-sans)" font-size="12" font-weight="600">${esc(wv.label)}</text>`;
    svg += `<rect x="${padL}" y="${y + 2}" width="${barW}" height="24" rx="2" fill="var(--bg-recessed)" />`;
    segs.forEach((seg) => {
      if (seg.val <= 0) return;
      const w = Math.max(3, (seg.val / maxVal) * barW);
      svg += `<rect x="${cursor}" y="${y + 2}" width="${w}" height="24" fill="${seg.color}" />`;
      cursor += w;
    });
    svg += `<text x="${cursor + 8}" y="${y + 18}" fill="var(--ink-primary)" font-family="var(--font-mono)" font-size="11.5" font-weight="600">${wv.count} · ${esc(formatInr(wv.total))}</text>`;
    svg += `</g>`;
  });
  svg += `</svg>`;
  const host = $("#chartWaves");
  host.innerHTML = svg;
  bindSvgTooltips(host);
  host.querySelectorAll("[data-wave]").forEach((el) => {
    el.addEventListener("click", () => {
      state.approvalWave = el.dataset.wave;
      $$("#waveFilterGroup .filter-pill").forEach((b) =>
        b.classList.toggle("active", b.dataset.wave === state.approvalWave)
      );
      renderApprovalView();
      switchView("approval");
    });
  });
}

function renderDonutChart(findings) {
  const map = new Map();
  for (const f of findings) {
    const k = f.environment_or_dept || "Other";
    map.set(k, (map.get(k) || 0) + f.estimated_monthly_saving_inr);
  }
  const sorted = Array.from(map.entries())
    .map(([name, val]) => ({ name, val }))
    .sort((a, b) => b.val - a.val);
  const total = sorted.reduce((a, x) => a + x.val, 0) || 1;

  const size = 210;
  const cx = size / 2;
  const cy = size / 2;
  const r = 74;
  const strokeW = 28;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  let arcs = "";
  const slices = sorted.map((item, idx) => {
    const color = DONUT_PALETTE[idx % DONUT_PALETTE.length];
    const frac = item.val / total;
    const len = frac * circ;
    const arc = `<circle class="donut-arc chart-bar-interactive" data-idx="${idx}" cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-width="${strokeW}" stroke-dasharray="${len} ${circ}" stroke-dashoffset="${-offset}" transform="rotate(-90 ${cx} ${cy})" data-tip="${esc(item.name)}: ${esc(formatInr(item.val))}/mo (${(frac * 100).toFixed(1)}%)" />`;
    offset += len;
    arcs += arc;
    return { ...item, color, pct: (frac * 100).toFixed(1), idx };
  });

  const svg = `
      <svg viewBox="0 0 ${size} ${size}" width="210" height="210" role="img" aria-label="Savings by department">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--bg-recessed)" stroke-width="${strokeW}" />
        ${arcs}
        <text id="donutCenterTop" x="${cx}" y="${cy - 4}" text-anchor="middle" fill="var(--ink-muted)" font-family="var(--font-mono)" font-size="10">TOTAL WASTE</text>
        <text id="donutCenterVal" x="${cx}" y="${cy + 15}" text-anchor="middle" fill="var(--ink-primary)" font-family="var(--font-mono)" font-size="14" font-weight="700">${esc(formatInr(total))}</text>
      </svg>
    `;

  const legendHtml = slices
    .map(
      (s) => `
      <div class="donut-leg-row" data-idx="${s.idx}">
        <div class="donut-leg-left">
          <i class="swatch" style="background:${s.color}"></i>
          <span class="donut-leg-name">${esc(s.name)}</span>
        </div>
        <span class="donut-leg-val">${esc(formatInr(s.val))} (${s.pct}%)</span>
      </div>`
    )
    .join("");

  const host = $("#chartDonut");
  host.innerHTML = `${svg}<div class="donut-legend">${legendHtml}</div>`;
  bindSvgTooltips(host);

  const centerTop = host.querySelector("#donutCenterTop");
  const centerVal = host.querySelector("#donutCenterVal");
  const focusSlice = (idx) => {
    const s = slices[idx];
    if (!s) {
      centerTop.textContent = "TOTAL WASTE";
      centerVal.textContent = formatInr(total);
      host.querySelectorAll(".donut-leg-row").forEach((r) => r.classList.remove("is-active"));
      return;
    }
    centerTop.textContent = s.name.toUpperCase().slice(0, 14);
    centerVal.textContent = formatInr(s.val);
    host.querySelectorAll(".donut-leg-row").forEach((r) =>
      r.classList.toggle("is-active", Number(r.dataset.idx) === idx)
    );
  };

  host.querySelectorAll("[data-idx]").forEach((el) => {
    el.addEventListener("mouseenter", () => focusSlice(Number(el.dataset.idx)));
    el.addEventListener("mouseleave", () => focusSlice(-1));
  });
}

function bindSvgTooltips(container) {
  container.querySelectorAll("[data-tip]").forEach((el) => {
    el.addEventListener("mouseenter", (e) => showTooltip(e, esc(el.dataset.tip)));
    el.addEventListener("mousemove", moveTooltip);
    el.addEventListener("mouseleave", hideTooltip);
  });
}

// --------------------------------------------------------------------------
// View 2: Findings & RAG Forensic Dossier
// --------------------------------------------------------------------------
function populateCategoryFilter(findings) {
  const sel = $("#categoryFilterSelect");
  const cats = Array.from(new Set(findings.map((f) => f.category)));
  sel.innerHTML = `<option value="ALL">All Categories (${cats.length})</option>` +
    cats.map((c) => `<option value="${esc(c)}">${esc(CATEGORY_LABELS[c] || c)}</option>`).join("");
  sel.value = cats.includes(state.filters.category) ? state.filters.category : "ALL";
}

function getFilteredFindings() {
  const findings = state.run?.findings || [];
  const { risk, domain, category, search } = state.filters;
  const q = search.trim().toLowerCase();
  return findings.filter((f) => {
    if (risk !== "ALL" && f.risk_level !== risk) return false;
    if (domain !== "ALL" && f.entity_type !== domain) return false;
    if (category !== "ALL" && f.category !== category) return false;
    if (q) {
      const hay = [
        f.finding_id,
        f.entity_id,
        f.entity_name,
        f.environment_or_dept,
        f.current_sku_or_type,
        f.rule_id,
        f.rule_name,
        f.ai_explanation,
        JSON.stringify(f.evidence || {}),
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderFindingsView() {
  const all = state.run?.findings || [];
  const filtered = getFilteredFindings();
  $("#findingsShowingCount").textContent = `SHOWING ${filtered.length} OF ${all.length} FINDINGS`;
  const hasFilter =
    state.filters.risk !== "ALL" ||
    state.filters.domain !== "ALL" ||
    state.filters.category !== "ALL" ||
    state.filters.search.trim() !== "";
  $("#clearFiltersBtn").hidden = !hasFilter;

  if (filtered.length && !filtered.some((f) => f.finding_id === state.selectedFindingId)) {
    state.selectedFindingId = filtered[0].finding_id;
  }

  const tbody = $("#findingsTableBody");
  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:32px; color:var(--ink-muted);">No findings match your current filters.</td></tr>`;
    $("#findingDossier").innerHTML = `<div class="empty-dossier">No finding selected.</div>`;
    return;
  }

  tbody.innerHTML = filtered
    .map((f) => {
      const sel = f.finding_id === state.selectedFindingId ? "is-selected" : "";
      const domainLbl = f.entity_type === "user_licence" ? "M365" : "Azure";
      return `
          <tr class="${sel}" data-fid="${esc(f.finding_id)}">
            <td class="mono-id">${esc(f.finding_id)}</td>
            <td>
              <div class="entity-main">${esc(f.entity_name)}</div>
              <div class="entity-sub">${esc(f.entity_id)} · ${esc(domainLbl)} · ${esc(f.environment_or_dept)}</div>
            </td>
            <td><span class="sku-tag">${esc(f.current_sku_or_type)}</span></td>
            <td><span class="risk-tag risk-${esc(f.risk_level)}">${esc(f.risk_level)}</span></td>
            <td class="num-col"><strong>${esc(formatInr(f.estimated_monthly_saving_inr))}</strong></td>
            <td>${esc(f.recommended_target)}</td>
          </tr>
        `;
    })
    .join("");

  tbody.querySelectorAll("tr[data-fid]").forEach((tr) => {
    tr.addEventListener("click", () => {
      state.selectedFindingId = tr.dataset.fid;
      tbody.querySelectorAll("tr").forEach((r) => r.classList.toggle("is-selected", r === tr));
      renderSelectedDossier();
      if (window.innerWidth <= 1260) {
        $("#findingDossier").scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  });

  renderSelectedDossier();
}

function formatEvidenceKey(k) {
  return k.replace(/_/g, " ");
}

function renderSelectedDossier() {
  const host = $("#findingDossier");
  const findings = state.run?.findings || [];
  const f = findings.find((item) => item.finding_id === state.selectedFindingId);
  if (!f) {
    host.innerHTML = `<div class="empty-dossier">Select any finding to inspect deterministic math, evidence telemetry, and RAG policy citations.</div>`;
    return;
  }

  const evEntries = Object.entries(f.evidence || {});
  const evidenceHtml = evEntries.length
    ? evEntries
      .map(
        ([k, v]) => `
        <div class="ev-item">
          <div class="ev-key">${esc(formatEvidenceKey(k))}</div>
          <div class="ev-val">${esc(typeof v === "object" ? JSON.stringify(v) : String(v))}</div>
        </div>`
      )
      .join("")
    : `<div class="ev-item"><div class="ev-key">Telemetry</div><div class="ev-val">No raw metrics attached</div></div>`;

  const chunks = f.policy_snippets || [];
  const policyHtml = chunks.length
    ? chunks
      .map(
        (c) => `
        <div class="policy-card">
          <div class="policy-card-head">
            <span class="policy-cite">${esc(c.source_file)} § ${esc(c.section_title)}</span>
            <span class="policy-score">RAG SCORE ${(Number(c.score) || 0).toFixed(2)}</span>
          </div>
          <div class="policy-content">${esc(c.content)}</div>
        </div>`
      )
      .join("")
    : `<div class="empty-dossier" style="padding:14px;">No RAG policy chunks attached.</div>`;

  host.innerHTML = `
      <div class="dossier-head">
        <div>
          <span class="mono-label">${esc(f.finding_id)} · ${esc(f.entity_id)} · ${esc(f.rule_id)}</span>
          <h3 class="dossier-name">${esc(f.entity_name)}</h3>
          <div class="entity-sub">${esc(f.rule_name)} · Owner: ${esc(f.owner_name)} &lt;${esc(f.owner_email)}&gt;</div>
        </div>
        <span class="risk-tag risk-${esc(f.risk_level)}">${esc(f.risk_level)} RISK</span>
      </div>

      ${f.requires_executive_signoff
      ? `<div class="dossier-exec-alert">POLICY GUARDRAIL: Executive / VIP / Protected Tier sign-off required (${esc(f.approval_tier)}).</div>`
      : ""
    }

      <div class="dossier-math-strip">
        <div class="math-cell">
          <span>CURRENT COST</span>
          <strong>${esc(formatInr(f.current_monthly_cost_inr))}/mo</strong>
        </div>
        <div class="math-cell">
          <span>MONTHLY SAVING</span>
          <strong class="accent-emerald">${esc(formatInr(f.estimated_monthly_saving_inr))}/mo</strong>
        </div>
        <div class="math-cell">
          <span>ANNUAL SAVING</span>
          <strong>${esc(formatInr(f.estimated_annual_saving_inr))}/yr</strong>
        </div>
      </div>

      <div class="dossier-section">
        <div class="dossier-section-head">
          <span class="mono-label">AI EXPLANATION &amp; APPROVAL TIER</span>
          <span class="mono-tag muted">${esc(f.generated_by)} · ${esc(f.approval_tier)}</span>
        </div>
        <div class="rationale-box">${esc(f.ai_explanation)}</div>
      </div>

      <div class="dossier-section">
        <div class="dossier-section-head">
          <span class="mono-label">OBSERVED TELEMETRY EVIDENCE</span>
        </div>
        <div class="evidence-grid">${evidenceHtml}</div>
      </div>

      <div class="dossier-section">
        <div class="dossier-section-head">
          <span class="mono-label">RETRIEVED GOVERNANCE POLICIES (RAG)</span>
          <span class="mono-tag muted">${chunks.length} CHUNKS</span>
        </div>
        <div class="policy-cards">${policyHtml}</div>
      </div>
    `;
}

// --------------------------------------------------------------------------
// View 3: LangGraph HITL Approval Gate
// --------------------------------------------------------------------------
function getVisiblePlanItems() {
  const items = state.run?.plan_items || [];
  if (state.approvalWave === "ALL") return items;
  const waveNum = Number(state.approvalWave);
  return items.filter((p) => p.wave_number === waveNum);
}

function renderApprovalView() {
  const run = state.run;
  const allItems = run?.plan_items || [];
  const visible = getVisiblePlanItems();
  const banner = $("#hitlBanner");

  if (!run || run.is_interrupted) {
    banner.className = "gate-banner gate-paused";
    $("#gateBannerChip").textContent = "LANGGRAPH INTERRUPT() ACTIVE";
    $("#gateBannerText").textContent =
      "Workflow is paused at approval_gate. Zero owner emails have been drafted and zero tasks have been written to SQLite. Select approved items below to resume execution.";
  } else {
    banner.className = "gate-banner gate-completed";
    $("#gateBannerChip").textContent = `WORKFLOW STATUS: ${run.run_status}`;
    $("#gateBannerText").textContent =
      "Approval decisions have been processed. You can still adjust selections and re-execute approved items via SQLite fallback if needed.";
  }

  $("#approvalFilterMeta").textContent = `SHOWING ${visible.length} OF ${allItems.length} PLAN ITEMS`;
  const tbody = $("#planTableBody");

  if (!visible.length) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center; padding:32px; color:var(--ink-muted);">Run an audit scan to generate the 3-Wave remediation plan.</td></tr>`;
    updateExecutionDock();
    return;
  }

  tbody.innerHTML = visible
    .map((p) => {
      const dec = state.decisions[p.plan_item_id] || { approved: false, note: "" };
      return `
          <tr class="${dec.approved ? "is-selected" : ""}" data-pid="${esc(p.plan_item_id)}">
            <td class="chk-col">
              <input class="row-check plan-chk" type="checkbox" data-pid="${esc(p.plan_item_id)}" ${dec.approved ? "checked" : ""} />
            </td>
            <td class="mono-id">#${p.priority_rank}</td>
            <td class="mono-id">${esc(p.plan_item_id)}</td>
            <td>
              <span class="wave-pill">Wave ${p.wave_number} · ${p.sla_days}d</span>
              <div class="entity-sub">Due ${esc(p.deadline)}</div>
            </td>
            <td><span class="risk-tag risk-${esc(p.risk_level)}">${esc(p.risk_level)}</span></td>
            <td>
              <div class="entity-main">${esc(p.entity_name)}</div>
              <div class="entity-sub">${esc(p.recommended_action)}</div>
            </td>
            <td>
              <div>${esc(p.owner_name)}</div>
              <div class="entity-sub">${esc(p.owner_email)}</div>
            </td>
            <td class="num-col"><strong>${esc(formatInr(p.estimated_monthly_saving_inr))}</strong></td>
            <td>
              <input class="note-input plan-note" type="text" data-pid="${esc(p.plan_item_id)}" value="${esc(dec.note)}" placeholder="Optional approval note…" />
            </td>
          </tr>
        `;
    })
    .join("");

  tbody.querySelectorAll("tr[data-pid]").forEach((tr) => {
    tr.addEventListener("click", (e) => {
      if (e.target.closest("input")) return;
      const chk = tr.querySelector(".plan-chk");
      if (!chk) return;
      chk.checked = !chk.checked;
      chk.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  tbody.querySelectorAll(".plan-chk").forEach((chk) => {
    chk.addEventListener("change", (e) => {
      const pid = chk.dataset.pid;
      state.decisions[pid] = state.decisions[pid] || { approved: false, note: "" };
      state.decisions[pid].approved = e.target.checked;
      chk.closest("tr")?.classList.toggle("is-selected", e.target.checked);
      updateExecutionDock();
    });
  });

  tbody.querySelectorAll(".plan-note").forEach((inp) => {
    inp.addEventListener("input", () => {
      const pid = inp.dataset.pid;
      state.decisions[pid] = state.decisions[pid] || { approved: false, note: "" };
      state.decisions[pid].note = inp.value;
    });
  });

  updateExecutionDock();
}

function updateExecutionDock() {
  const allItems = state.run?.plan_items || [];
  const visible = getVisiblePlanItems();
  let count = 0;
  let sum = 0;
  for (const item of allItems) {
    if (state.decisions[item.plan_item_id]?.approved) {
      count += 1;
      sum += item.estimated_monthly_saving_inr;
    }
  }
  $("#dockSelectedCount").textContent = String(count);
  $("#dockTotalCount").textContent = String(allItems.length);
  $("#dockSelectedSaving").textContent = `${formatInr(sum)}/mo`;
  $("#executeApprovedBtn").disabled = count === 0 || !state.run;

  const allVisChecked = visible.length > 0 && visible.every((p) => state.decisions[p.plan_item_id]?.approved);
  $("#toggleVisibleCheck").checked = allVisChecked;
}

function applyApprovalPreset(preset) {
  const items = state.run?.plan_items || [];
  for (const item of items) {
    const existing = state.decisions[item.plan_item_id] || { approved: false, note: "" };
    let approved = false;
    if (preset === "wave1") approved = item.wave_number === 1;
    else if (preset === "wave1_2") approved = item.wave_number === 1 || item.wave_number === 2;
    else if (preset === "all") approved = true;
    else approved = false;
    state.decisions[item.plan_item_id] = { ...existing, approved };
  }
  renderApprovalView();
}

async function executeApprovedDecisions() {
  if (!state.run) return;
  const btn = $("#executeApprovedBtn");
  btn.disabled = true;
  const decisionsPayload = {};
  for (const item of state.run.plan_items || []) {
    const d = state.decisions[item.plan_item_id] || { approved: false, note: "" };
    decisionsPayload[item.plan_item_id] = {
      status: d.approved ? "APPROVED" : "REJECTED",
      note: d.note || "",
    };
  }

  try {
    const updated = await apiJson(`/api/audit/${encodeURIComponent(state.run.run_id)}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        decisions: decisionsPayload,
        llm_mode_override: $("#forceOfflineCheck").checked ? "offline" : "auto",
      }),
    });
    applyRunData(updated, true);
    await refreshRunsList();
    showToast(`Resumed LangGraph & executed ${updated.emails.length} approved actions.`);
    switchView("execution");
  } catch (err) {
    showToast(err.message, true);
    updateExecutionDock();
  }
}

// --------------------------------------------------------------------------
// View 4: Owner Outbox & SQLite Tracker
// --------------------------------------------------------------------------
function renderExecutionView() {
  const emails = state.run?.emails || [];
  const tasks = state.run?.tasks || [];

  $("#outboxCountTag").textContent = `${emails.length} EMAIL${emails.length === 1 ? "" : "S"}`;
  const outboxHost = $("#emailOutboxList");
  if (!emails.length) {
    outboxHost.innerHTML = `<div class="empty-dossier">No owner emails queued yet. Approve items in <strong>03 Project Plan &amp; HITL Gate</strong> to dispatch.</div>`;
  } else {
    outboxHost.innerHTML = emails
      .map(
        (em) => `
        <div class="email-card">
          <div class="email-card-head">
            <div>
              <span class="mono-id">${esc(em.email_id)} · ${esc(em.plan_item_id)} · ${esc(em.status)}</span>
              <div class="email-subj">${esc(em.subject)}</div>
              <div class="entity-sub">To: ${esc(em.recipient_name)} &lt;${esc(em.recipient_email)}&gt; · via ${esc(em.generated_by)}</div>
            </div>
            <button class="preset-btn copy-email-btn" type="button" data-eid="${esc(em.email_id)}">Copy</button>
          </div>
          <pre class="email-body">${esc(em.body)}</pre>
        </div>`
      )
      .join("");

    outboxHost.querySelectorAll(".copy-email-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const email = emails.find((e) => e.email_id === btn.dataset.eid);
        if (!email) return;
        try {
          await navigator.clipboard.writeText(`Subject: ${email.subject}\n\n${email.body}`);
          showToast(`Copied ${email.email_id} to clipboard.`);
        } catch {
          showToast("Clipboard permission denied.", true);
        }
      });
    });
  }

  const completed = tasks.filter((t) => t.status === "COMPLETED").length;
  const realizedSum = tasks.reduce((acc, t) => acc + (t.realized_monthly_saving_inr || 0), 0);
  const pct = tasks.length ? Math.round((completed / tasks.length) * 100) : 0;

  $("#tasksProgressLabel").textContent = `${completed} / ${tasks.length} COMPLETED (${pct}%)`;
  $("#tasksRealizedLabel").textContent = `REALIZED: ${formatInr(realizedSum)}/MO`;
  $("#tasksProgressFill").style.width = `${pct}%`;

  const tasksHost = $("#tasksTrackerList");
  if (!tasks.length) {
    tasksHost.innerHTML = `<div class="empty-dossier">No remediation tasks logged yet.</div>`;
    return;
  }

  tasksHost.innerHTML = tasks
    .map(
      (t) => `
      <div class="task-row ${t.status === "COMPLETED" ? "is-completed" : ""}">
        <div>
          <span class="mono-id">${esc(t.task_id)} · ${esc(t.wave)} · Due ${esc(t.deadline)}</span>
          <div class="task-title">${esc(t.title)}</div>
          <div class="task-meta">Owner: ${esc(t.owner_name)} · Est. ${esc(formatInr(t.estimated_monthly_saving_inr))}/mo · Realized <strong class="${t.realized_monthly_saving_inr > 0 ? "accent-emerald" : ""}">${esc(formatInr(t.realized_monthly_saving_inr))}/mo</strong></div>
        </div>
        <div class="task-controls">
          <select class="task-select" data-tid="${esc(t.task_id)}" aria-label="Status for ${esc(t.task_id)}">
            ${["OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
          .map((st) => `<option value="${st}" ${t.status === st ? "selected" : ""}>${st}</option>`)
          .join("")}
          </select>
        </div>
      </div>`
    )
    .join("");

  tasksHost.querySelectorAll(".task-select").forEach((sel) => {
    sel.addEventListener("change", async () => {
      if (!state.run) return;
      try {
        const updated = await apiJson(
          `/api/runs/${encodeURIComponent(state.run.run_id)}/tasks/${encodeURIComponent(sel.dataset.tid)}`,
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: sel.value }),
          }
        );
        applyRunData(updated, true);
        showToast(`${sel.dataset.tid} marked ${sel.value}.`);
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

async function completeWaveTasks(wavePrefix) {
  if (!state.run) return;
  try {
    const updated = await apiJson(
      `/api/runs/${encodeURIComponent(state.run.run_id)}/tasks/complete-wave`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wave_prefix: wavePrefix }),
      }
    );
    applyRunData(updated, true);
    showToast(
      wavePrefix
        ? `Marked ${updated.tasks_completed_count} ${wavePrefix} tasks completed.`
        : `Marked all ${updated.tasks_completed_count} tasks completed.`
    );
  } catch (err) {
    showToast(err.message, true);
  }
}

// --------------------------------------------------------------------------
// View 5: 30-Row Accuracy Benchmark & Policy Q&A
// --------------------------------------------------------------------------
async function loadBenchmark() {
  const btn = $("#runBenchmarkBtn");
  btn.disabled = true;
  btn.textContent = "Evaluating…";
  try {
    const report = await apiJson("/api/benchmark");
    state.benchmark = report;
    renderBenchmark(report);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run 30-Row Benchmark";
  }
}

function renderBenchmark(report) {
  $("#benchmarkHeadlineBar").textContent = report.headline;
  $("#bmTP").textContent = `${report.true_positives} / ${report.expected_waste_count}`;
  $("#bmFP").textContent = String(report.false_positives);
  $("#bmRecall").textContent = `${(report.recall * 100).toFixed(1)}%`;
  $("#bmPrecision").textContent = `${(report.precision * 100).toFixed(1)}%`;
  $("#bmRiskMatch").textContent = `${(report.risk_accuracy_on_tp * 100).toFixed(1)}%`;

  $("#cmTPVal").textContent = String(report.true_positives);
  $("#cmFNVal").textContent = String(report.false_negatives);
  $("#cmFPVal").textContent = String(report.false_positives);
  $("#cmTNVal").textContent = String(report.true_negatives);

  $$(".cm-cell").forEach((cell) =>
    cell.classList.toggle("is-active", cell.dataset.outcome === state.benchmarkFilter)
  );

  const rows = (report.rows || []).filter(
    (r) => state.benchmarkFilter === "ALL" || r.outcome === state.benchmarkFilter
  );
  $("#benchmarkTableBody").innerHTML = rows
    .map(
      (r) => `
      <tr>
        <td class="mono-id">${esc(r.entity_id)}</td>
        <td>
          <div class="entity-main">${esc(r.entity_name)}</div>
          <div class="entity-sub">${esc(r.entity_type)}</div>
        </td>
        <td><span class="sku-tag">${esc(r.outcome)}</span></td>
        <td>${r.expected_is_waste ? `Waste (${esc(r.expected_risk)})` : "Healthy"}</td>
        <td>${r.predicted_is_waste ? `Waste (${esc(r.predicted_risk)})` : "Healthy"}</td>
        <td><span class="${r.risk_match ? "accent-emerald" : "accent-crimson"}">${r.risk_match ? "MATCH" : "MISMATCH"}</span></td>
        <td style="font-size:12px; color:var(--ink-secondary);">${esc(r.notes)}</td>
      </tr>`
    )
    .join("");
}

async function submitPolicyQuestion(question) {
  const q = (question || "").trim();
  if (!q) return;
  const btn = $("#policyQaSubmitBtn");
  btn.disabled = true;
  try {
    const res = await apiJson("/api/policy/qa", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    });
    $("#policyModeTag").textContent = String(res.mode || "OFFLINE-RAG").toUpperCase();
    const chunksHtml = (res.chunks || [])
      .map(
        (c) => `
        <div class="policy-card" style="margin-top:8px;">
          <div class="policy-card-head">
            <span class="policy-cite">${esc(c.source_file)} § ${esc(c.section_title)}</span>
            <span class="policy-score">SCORE ${(Number(c.score) || 0).toFixed(2)}</span>
          </div>
          <div class="policy-content">${esc(c.content)}</div>
        </div>`
      )
      .join("");

    $("#policyQaOutput").innerHTML = `
        <div class="qa-answer-text">${esc(res.answer)}</div>
        <div style="margin-top:12px;"><span class="mono-label">CITATIONS: ${esc((res.citations || []).join(" · "))}</span></div>
        ${chunksHtml}
      `;
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
  }
}

// --------------------------------------------------------------------------
// Audit Execution, Runs History & Configuration Drawer
// --------------------------------------------------------------------------
async function refreshRunsList() {
  try {
    const data = await apiJson("/api/runs");
    state.runsList = data.runs || [];
    const sel = $("#savedRunsSelect");
    const current = state.run?.run_id || "";
    sel.innerHTML =
      `<option value="">Saved runs (${state.runsList.length})…</option>` +
      state.runsList
        .slice(0, 15)
        .map(
          (r) =>
            `<option value="${esc(r.run_id)}" ${r.run_id === current ? "selected" : ""}>${esc(r.run_id)} · ${r.total_findings} items · ${esc(formatInr(r.planned_monthly_saving_inr))}/mo</option>`
        )
        .join("");
  } catch {
    // ignore on transient boot
  }
}

async function loadRunById(runId) {
  if (!runId) return;
  try {
    const bundle = await apiJson(`/api/runs/${encodeURIComponent(runId)}`);
    applyRunData(bundle, true);
    showToast(`Loaded ${runId} from SQLite.`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function runAuditScan() {
  if (state.isScanning) return;
  state.isScanning = true;
  const btn = $("#runAuditBtn");
  const txt = $("#runAuditBtnText");
  btn.classList.add("is-loading");
  btn.disabled = true;
  txt.textContent = "Scanning…";

  try {
    const fd = new FormData();
    fd.append("data_mode", state.dataMode);
    fd.append("reference_date", $("#refDateInput").value || "2026-12-08");
    fd.append("inactive_days_threshold", $("#inactiveDaysRange").value);
    fd.append("low_cpu_percent_threshold", $("#lowCpuRange").value);
    fd.append("force_offline", $("#forceOfflineCheck").checked ? "true" : "false");

    if (state.dataMode === "upload") {
      const uFile = $("#usersCsvInput").files[0];
      const cFile = $("#cloudCsvInput").files[0];
      if (!uFile && !cFile) {
        throw new Error("Select at least one CSV (Cloud Resources CSV or Users CSV) in Configure.");
      }
      if (uFile) fd.append("users_csv", uFile);
      if (cFile) fd.append("cloud_csv", cFile);
    }

    const payload = await apiJson("/api/audit/start", {
      method: "POST",
      body: fd,
    });
    applyRunData(payload, true);
    await refreshRunsList();
    closeDrawer();
    showToast(`Scan complete: ${payload.summary.total_findings} items flagged. LangGraph paused at HITL gate.`);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    state.isScanning = false;
    btn.classList.remove("is-loading");
    btn.disabled = false;
    txt.textContent = "Run Audit Scan";
  }
}

function openDrawer() {
  $("#drawerBackdrop").hidden = false;
  $("#configDrawer").hidden = false;
}

function closeDrawer() {
  $("#drawerBackdrop").hidden = true;
  $("#configDrawer").hidden = true;
}

// --------------------------------------------------------------------------
// Event Binding & Boot
// --------------------------------------------------------------------------
function bindEvents() {
  $("#themeToggleBtn").addEventListener("click", toggleTheme);
  $("#openDrawerBtn").addEventListener("click", openDrawer);
  $("#closeDrawerBtn").addEventListener("click", closeDrawer);
  $("#drawerBackdrop").addEventListener("click", closeDrawer);

  $("#runAuditBtn").addEventListener("click", runAuditScan);
  $("#drawerRunScanBtn").addEventListener("click", runAuditScan);

  $("#savedRunsSelect").addEventListener("change", (e) => {
    if (e.target.value) loadRunById(e.target.value);
  });

  $$(".view-tab").forEach((btn) =>
    btn.addEventListener("click", () => switchView(btn.dataset.view))
  );

  $$(".pipe-node").forEach((btn) =>
    btn.addEventListener("click", () => switchView(btn.dataset.targetView))
  );

  // Data mode switcher
  $$("#dataModeGroup .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.dataMode = btn.dataset.mode;
      $$("#dataModeGroup .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      $("#uploadDropzones").hidden = state.dataMode !== "upload";
    });
  });

  $("#inactiveDaysRange").addEventListener("input", (e) => {
    $("#inactiveDaysValue").textContent = `${e.target.value} days`;
  });
  $("#lowCpuRange").addEventListener("input", (e) => {
    $("#lowCpuValue").textContent = `${Number(e.target.value).toFixed(1)}%`;
  });

  // Findings filters
  $$("#riskFilterGroup .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.filters.risk = btn.dataset.risk;
      $$("#riskFilterGroup .filter-pill").forEach((b) => b.classList.toggle("active", b === btn));
      renderFindingsView();
    });
  });

  $$("#domainFilterGroup .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.filters.domain = btn.dataset.domain;
      $$("#domainFilterGroup .filter-pill").forEach((b) => b.classList.toggle("active", b === btn));
      renderFindingsView();
    });
  });

  $("#categoryFilterSelect").addEventListener("change", (e) => {
    state.filters.category = e.target.value;
    renderFindingsView();
  });

  $("#findingsSearchInput").addEventListener("input", (e) => {
    state.filters.search = e.target.value;
    renderFindingsView();
  });

  $("#clearFiltersBtn").addEventListener("click", () => {
    state.filters = { risk: "ALL", domain: "ALL", category: "ALL", search: "" };
    $$("#riskFilterGroup .filter-pill").forEach((b) =>
      b.classList.toggle("active", b.dataset.risk === "ALL")
    );
    $$("#domainFilterGroup .filter-pill").forEach((b) =>
      b.classList.toggle("active", b.dataset.domain === "ALL")
    );
    $("#categoryFilterSelect").value = "ALL";
    $("#findingsSearchInput").value = "";
    renderFindingsView();
  });

  // Approval view filters & presets
  $$("#waveFilterGroup .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.approvalWave = btn.dataset.wave;
      $$("#waveFilterGroup .filter-pill").forEach((b) => b.classList.toggle("active", b === btn));
      renderApprovalView();
    });
  });

  $$("[data-preset]").forEach((btn) =>
    btn.addEventListener("click", () => applyApprovalPreset(btn.dataset.preset))
  );

  $("#toggleVisibleCheck").addEventListener("change", (e) => {
    const checked = e.target.checked;
    for (const item of getVisiblePlanItems()) {
      state.decisions[item.plan_item_id] = state.decisions[item.plan_item_id] || { approved: false, note: "" };
      state.decisions[item.plan_item_id].approved = checked;
    }
    renderApprovalView();
  });

  $("#executeApprovedBtn").addEventListener("click", executeApprovedDecisions);

  // Outbox & Tasks bulk completion
  $("#completeWave1Btn").addEventListener("click", () => completeWaveTasks("Wave 1"));
  $("#completeAllTasksBtn").addEventListener("click", () => completeWaveTasks(null));

  // Benchmark & Policy Q&A
  $("#runBenchmarkBtn").addEventListener("click", loadBenchmark);
  $$(".cm-cell").forEach((cell) => {
    cell.addEventListener("click", () => {
      state.benchmarkFilter =
        state.benchmarkFilter === cell.dataset.outcome ? "ALL" : cell.dataset.outcome;
      if (state.benchmark) renderBenchmark(state.benchmark);
    });
  });
  $("#cmResetFilterBtn").addEventListener("click", () => {
    state.benchmarkFilter = "ALL";
    if (state.benchmark) renderBenchmark(state.benchmark);
  });

  $$(".qa-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("#policyQaInput").value = chip.dataset.q;
      submitPolicyQuestion(chip.dataset.q);
    });
  });
  $("#policyQaForm").addEventListener("submit", (e) => {
    e.preventDefault();
    submitPolicyQuestion($("#policyQaInput").value);
  });

  // Keyboard shortcuts: 1-5 view switching, ArrowUp/ArrowDown in findings
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDrawer();
      return;
    }
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const views = ["overview", "findings", "approval", "execution", "benchmark"];
    if (/^[1-5]$/.test(e.key)) {
      switchView(views[Number(e.key) - 1]);
      return;
    }
    if (state.view === "findings" && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      const list = getFilteredFindings();
      if (!list.length) return;
      e.preventDefault();
      const idx = list.findIndex((f) => f.finding_id === state.selectedFindingId);
      const nextIdx =
        e.key === "ArrowDown"
          ? Math.min(list.length - 1, idx + 1)
          : Math.max(0, idx - 1);
      state.selectedFindingId = list[nextIdx].finding_id;
      renderFindingsView();
      const rowEl = $(`#findingsTableBody tr[data-fid="${state.selectedFindingId}"]`);
      rowEl?.scrollIntoView({ block: "nearest" });
    }
  });
}

async function boot() {
  initTheme();
  bindEvents();

  try {
    const health = await apiJson("/api/health");
    $("#headerEngineTag").textContent = String(health.provider_detected || "OFFLINE-POLICY-ENGINE").toUpperCase();
    $("#detectedProviderNote").textContent = `Detected provider: ${health.provider_detected}`;
    $("#pricingDisclaimer").textContent = health.disclaimer || "";
    if (health.provider_detected && health.provider_detected !== "offline-policy-engine") {
      $("#forceOfflineCheck").checked = false;
    }
  } catch {
    $("#headerEngineTag").textContent = "API CONNECTION ERROR";
  }

  await refreshRunsList();
  // Load latest saved run if present, else immediately run a fresh sample audit
  if (state.runsList.length > 0) {
    await loadRunById(state.runsList[0].run_id);
  } else {
    await runAuditScan();
  }
}

document.addEventListener("DOMContentLoaded", boot);
})();
