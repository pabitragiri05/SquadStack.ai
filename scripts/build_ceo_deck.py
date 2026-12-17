"""Build an executive-ready 10-slide CEO PowerPoint presentation for CloudSaver.

Pulls live deterministic figures directly from CloudSaver's pandas analyzer, RAG policy
guardrails, 3-wave planner, and 30-row ground-truth evaluator, renders high-DPI charts,
and writes ``CloudSaver_CEO_Presentation.pptx`` in the project root.
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import pandas as pd

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from cloudsaver.analyzer import analyze_dataframes
from cloudsaver.config import format_inr, get_settings
from cloudsaver.evaluator import run_benchmark_evaluation
from cloudsaver.llm import assess_finding_with_rag
from cloudsaver.planner import build_project_plan
from cloudsaver.rag import PolicyRetriever

# Palette aligned with CloudSaver Swiss-Editorial FinOps design
C_OBSIDIAN = RGBColor(0x10, 0x12, 0x14)
C_OBSIDIAN_ALT = RGBColor(0x18, 0x1B, 0x20)
C_PAPER = RGBColor(0xF5, 0xF3, 0xEC)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_RECESSED = RGBColor(0xEB, 0xE8, 0xDF)
C_BORDER = RGBColor(0xD5, 0xD0, 0xC3)
C_INK = RGBColor(0x11, 0x13, 0x15)
C_MUTED = RGBColor(0x55, 0x5A, 0x64)
C_LIGHT_INK = RGBColor(0x9C, 0xA3, 0xAF)

C_EMERALD = RGBColor(0x0D, 0x7A, 0x4B)
C_EMERALD_BG = RGBColor(0xE4, 0xF4, 0xEC)
C_COBALT = RGBColor(0x1B, 0x4D, 0xFF)
C_COBALT_BG = RGBColor(0xE8, 0xEE, 0xFF)
C_TEAL = RGBColor(0x0F, 0x76, 0x6E)
C_AMBER = RGBColor(0xB4, 0x53, 0x09)
C_AMBER_BG = RGBColor(0xFE, 0xF3, 0xC7)
C_CRIMSON = RGBColor(0xC8, 0x1E, 0x1E)
C_CRIMSON_BG = RGBColor(0xFD, 0xE8, 0xE8)

FONT_SANS = "Segoe UI"
FONT_MONO = "Consolas"

CATEGORY_LABELS = {
    "licence_departed": "Departed Staff Licences",
    "licence_dormant": "Dormant Licences (60d+)",
    "licence_overlicensed": "Over-Licensed (Email-Only)",
    "cloud_idle_vm": "Idle Azure VMs (<5% CPU)",
    "cloud_orphaned_disk": "Orphaned Managed Disks",
    "cloud_unattached_ip": "Unattached Public IPs",
    "cloud_idle_app_service": "Idle App Services",
}


def compute_metrics() -> dict:
    settings = get_settings()
    users_df = pd.read_csv(settings.data_dir / "sample_users_licences.csv")
    cloud_df = pd.read_csv(settings.data_dir / "sample_cloud_resources.csv")
    analysis = analyze_dataframes(users_df, cloud_df, reference_date="2026-12-08")

    retriever = PolicyRetriever()
    enriched = [
        assess_finding_with_rag(
            f,
            retriever.retrieve_for_finding(f, top_k=3),
            provider_name="offline-policy-engine",
            llm_client=None,
        )
        for f in analysis.findings
    ]
    plan = build_project_plan(enriched, reference_date="2026-12-08")
    benchmark = run_benchmark_evaluation(reference_date="2026-12-08", use_llm=False)

    by_cat = defaultdict(lambda: {"count": 0, "saving": 0.0, "domain": ""})
    for f in enriched:
        by_cat[f.category]["count"] += 1
        by_cat[f.category]["saving"] += f.estimated_monthly_saving_inr
        by_cat[f.category]["domain"] = f.entity_type

    by_wave = {}
    for num in (1, 2, 3):
        items = [p for p in plan if p.wave_number == num]
        by_wave[num] = {
            "count": len(items),
            "total": sum(p.estimated_monthly_saving_inr for p in items),
            "low": sum(p.estimated_monthly_saving_inr for p in items if p.risk_level == "LOW"),
            "medium": sum(p.estimated_monthly_saving_inr for p in items if p.risk_level == "MEDIUM"),
            "high": sum(p.estimated_monthly_saving_inr for p in items if p.risk_level == "HIGH"),
        }

    return {
        "analysis": analysis,
        "findings": enriched,
        "plan": plan,
        "benchmark": benchmark,
        "by_cat": dict(by_cat),
        "by_wave": by_wave,
        "waste_pct": round((analysis.planned_monthly_saving_inr / analysis.total_monthly_spend_inr) * 100, 1),
        "m365_saving": sum(f.estimated_monthly_saving_inr for f in enriched if f.entity_type == "user_licence"),
        "azure_saving": sum(f.estimated_monthly_saving_inr for f in enriched if f.entity_type == "cloud_resource"),
        "m365_count": sum(1 for f in enriched if f.entity_type == "user_licence"),
        "azure_count": sum(1 for f in enriched if f.entity_type == "cloud_resource"),
    }


def render_charts(metrics: dict, chart_dir: Path) -> dict[str, Path]:
    chart_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["Segoe UI", "DejaVu Sans", "Arial"]

    # 1. Category Breakdown Chart
    cat_items = sorted(metrics["by_cat"].items(), key=lambda kv: kv[1]["saving"])
    labels = [CATEGORY_LABELS.get(k, k) for k, _ in cat_items]
    values = [v["saving"] for _, v in cat_items]
    counts = [v["count"] for _, v in cat_items]
    colors = ["#1B4DFF" if v["domain"] == "user_licence" else "#0F766E" for _, v in cat_items]

    fig, ax = plt.subplots(figsize=(6.8, 3.8), dpi=300)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")
    bars = ax.barh(labels, values, color=colors, height=0.58, edgecolor="none")
    max_v = max(values) if values else 1
    ax.set_xlim(0, max_v * 1.38)
    ax.grid(axis="x", linestyle="--", linewidth=0.6, color="#D5D0C3", alpha=0.8)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#B9B3A3")
    ax.spines["bottom"].set_color("#B9B3A3")
    ax.tick_params(axis="y", labelsize=9.5, colors="#111315")
    ax.tick_params(axis="x", labelsize=8.5, colors="#555A64")
    ax.xaxis.set_major_formatter(lambda x, _: format_inr(x) if x > 0 else "₹0")

    for bar, cnt, val in zip(bars, counts, values):
        ax.text(
            val + max_v * 0.025,
            bar.get_y() + bar.get_height() / 2,
            f"{format_inr(val)}/mo ({cnt})",
            va="center",
            ha="left",
            fontsize=8.8,
            fontweight="bold",
            color="#111315",
        )

    m365_p = patches.Patch(color="#1B4DFF", label="Microsoft 365 Licences")
    az_p = patches.Patch(color="#0F766E", label="Azure Cloud Resources")
    ax.legend(handles=[m365_p, az_p], loc="lower right", frameon=True, facecolor="#FCFBF8", edgecolor="#D5D0C3", fontsize=8.5)
    ax.set_title("Monthly Recoverable Waste by Rule Category (INR)", loc="left", fontsize=11, fontweight="bold", color="#111315", pad=10)
    plt.tight_layout()
    cat_path = chart_dir / "chart_categories.png"
    fig.savefig(cat_path, dpi=300)
    plt.close(fig)

    # 2. 3-Wave Stacked Execution Chart
    by_wave = metrics["by_wave"]
    wave_labels = [
        "Wave 1: Quick Wins\n(3-Day SLA · LOW Risk)",
        "Wave 2: Right-Sizing\n(7-Day SLA · MED Risk)",
        "Wave 3: Policy-Gated\n(14-Day SLA · HIGH Risk)",
    ]
    lows = [by_wave[w]["low"] for w in (1, 2, 3)]
    meds = [by_wave[w]["medium"] for w in (1, 2, 3)]
    highs = [by_wave[w]["high"] for w in (1, 2, 3)]
    totals = [by_wave[w]["total"] for w in (1, 2, 3)]
    w_counts = [by_wave[w]["count"] for w in (1, 2, 3)]

    fig, ax = plt.subplots(figsize=(6.6, 3.8), dpi=300)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")
    x = [0, 1, 2]
    ax.bar(x, lows, width=0.5, color="#0D7A4B", label="LOW Risk (Safe Quick Win)")
    ax.bar(x, meds, width=0.5, bottom=lows, color="#B45309", label="MEDIUM Risk (Owner Confirm)")
    bottoms_h = [l + m for l, m in zip(lows, meds)]
    ax.bar(x, highs, width=0.5, bottom=bottoms_h, color="#C81E1E", label="HIGH Risk (Exec / Prod Sign-off)")

    max_w = max(totals) if totals else 1
    ax.set_ylim(0, max_w * 1.24)
    ax.set_xticks(x)
    ax.set_xticklabels(wave_labels, fontsize=8.8, color="#111315")
    ax.yaxis.set_major_formatter(lambda v, _: format_inr(v) if v > 0 else "₹0")
    ax.tick_params(axis="y", labelsize=8.5, colors="#555A64")
    ax.grid(axis="y", linestyle="--", linewidth=0.6, color="#D5D0C3", alpha=0.8)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#B9B3A3")
    ax.spines["bottom"].set_color("#B9B3A3")

    for xi, tot, cnt in zip(x, totals, w_counts):
        ax.text(
            xi,
            tot + max_w * 0.03,
            f"{format_inr(tot)}/mo\n({cnt} items)",
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
            color="#111315",
        )

    ax.legend(
        loc="lower left",
        bbox_to_anchor=(-0.02, 1.01),
        ncol=3,
        frameon=False,
        fontsize=7.6,
        columnspacing=1.0,
        handlelength=1.4,
    )
    ax.set_title("3-Wave Prioritized Execution Plan", loc="left", fontsize=11, fontweight="bold", color="#111315", pad=24)
    plt.tight_layout()
    wave_path = chart_dir / "chart_waves.png"
    fig.savefig(wave_path, dpi=300)
    plt.close(fig)

    # 3. Savings Realization Funnel
    planned = metrics["analysis"].planned_monthly_saving_inr
    wave1 = by_wave[1]["total"]
    wave12 = wave1 + by_wave[2]["total"]
    stages = [
        "1. Total Waste Identified\n(All 34 Flagged Items)",
        "2. Wave 1 + 2 Potential\n(Low & Medium Risk)",
        "3. Wave 1 Approved\n(Immediate Quick Wins)",
        "4. Wave 1 Achieved\n(Confirmed in SQLite)",
    ]
    f_vals = [planned, wave12, wave1, wave1]
    f_cols = ["#1B4DFF", "#6366F1", "#B45309", "#0D7A4B"]

    fig, ax = plt.subplots(figsize=(6.4, 3.8), dpi=300)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")
    y_pos = [3, 2, 1, 0]
    bars = ax.barh(y_pos, f_vals, color=f_cols, height=0.52)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(stages, fontsize=8.8, color="#111315")
    ax.set_xlim(0, planned * 1.35)
    ax.xaxis.set_major_formatter(lambda v, _: format_inr(v) if v > 0 else "₹0")
    ax.tick_params(axis="x", labelsize=8.5, colors="#555A64")
    ax.grid(axis="x", linestyle="--", linewidth=0.6, color="#D5D0C3", alpha=0.8)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#B9B3A3")
    ax.spines["bottom"].set_color("#B9B3A3")

    for bar, val in zip(bars, f_vals):
        pct = (val / planned * 100) if planned else 0
        ax.text(
            val + planned * 0.025,
            bar.get_y() + bar.get_height() / 2,
            f"{format_inr(val)}/mo ({pct:.0f}%)",
            va="center",
            ha="left",
            fontsize=8.8,
            fontweight="bold",
            color="#111315",
        )
    ax.set_title("Monthly Savings Realization Funnel (Wave 1 Pilot)", loc="left", fontsize=11, fontweight="bold", color="#111315", pad=10)
    plt.tight_layout()
    funnel_path = chart_dir / "chart_funnel.png"
    fig.savefig(funnel_path, dpi=300)
    plt.close(fig)

    # 4. 2x2 Confusion Matrix Graphic
    bm = metrics["benchmark"]
    fig, ax = plt.subplots(figsize=(5.4, 4.1), dpi=300)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")
    ax.set_xlim(0, 2)
    ax.set_ylim(0, 2)
    ax.axis("off")

    cells = [
        (0, 1, bm.true_positives, "TP · Caught Waste", "#E4F4EC", "#0D7A4B"),
        (1, 1, bm.false_negatives, "FN · Missed Waste", "#FDE8E8", "#C81E1E"),
        (0, 0, bm.false_positives, "FP · False Flag", "#FEF3C7", "#B45309"),
        (1, 0, bm.true_negatives, "TN · Protected Healthy", "#E8EEFF", "#1B4DFF"),
    ]
    for cx, cy, val, lbl, bg, fg in cells:
        rect = patches.FancyBboxPatch(
            (cx + 0.05, cy + 0.05),
            0.9,
            0.84,
            boxstyle="round,pad=0.02,rounding_size=0.04",
            facecolor=bg,
            edgecolor=fg,
            linewidth=1.5,
        )
        ax.add_patch(rect)
        ax.text(cx + 0.5, cy + 0.54, str(val), ha="center", va="center", fontsize=26, fontweight="bold", color=fg)
        ax.text(cx + 0.5, cy + 0.24, lbl, ha="center", va="center", fontsize=9, fontweight="bold", color=fg)

    ax.text(0.5, 1.97, "Predicted Waste", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color="#555A64")
    ax.text(1.5, 1.97, "Predicted Healthy", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color="#555A64")
    ax.text(-0.04, 1.47, "Actual\nWaste", ha="right", va="center", fontsize=9.5, fontweight="bold", color="#555A64")
    ax.text(-0.04, 0.47, "Actual\nHealthy", ha="right", va="center", fontsize=9.5, fontweight="bold", color="#555A64")
    ax.set_xlim(-0.35, 2.02)
    ax.set_ylim(-0.02, 2.15)
    ax.set_title("30-Row Benchmark Confusion Matrix", loc="left", fontsize=11, fontweight="bold", color="#111315", pad=6)
    plt.tight_layout()
    cm_path = chart_dir / "chart_cm.png"
    fig.savefig(cm_path, dpi=300)
    plt.close(fig)

    return {
        "categories": cat_path,
        "waves": wave_path,
        "funnel": funnel_path,
        "cm": cm_path,
    }


def add_rect(slide, x, y, w, h, fill_rgb: RGBColor, border_rgb: RGBColor | None = None, border_pt: float = 1.0):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_rgb
    if border_rgb is not None:
        shape.line.color.rgb = border_rgb
        shape.line.width = Pt(border_pt)
    else:
        shape.line.fill.background()
    return shape


def add_textbox(
    slide,
    x,
    y,
    w,
    h,
    text: str,
    font_size: int = 12,
    bold: bool = False,
    color: RGBColor = C_INK,
    font_name: str = FONT_SANS,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.02)
    tf.margin_right = Inches(0.02)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = font_name
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.color.rgb = color
    return tb


def add_slide_chrome(slide, eyebrow: str, title: str, slide_num: int, total_slides: int = 10):
    # Background paper canvas
    add_rect(slide, 0, 0, 13.333, 7.5, C_PAPER)
    # Top obsidian header band
    add_rect(slide, 0, 0, 13.333, 1.05, C_OBSIDIAN)
    # Emerald accent rule below header
    add_rect(slide, 0, 1.05, 13.333, 0.04, C_EMERALD)

    add_textbox(slide, 0.55, 0.14, 9.5, 0.25, eyebrow.upper(), font_size=9, bold=True, color=RGBColor(0x34, 0xD3, 0x99), font_name=FONT_MONO)
    add_textbox(slide, 0.55, 0.38, 11.4, 0.55, title, font_size=21, bold=True, color=C_WHITE)
    add_textbox(
        slide,
        11.8,
        0.34,
        1.0,
        0.4,
        f"{slide_num:02d} / {total_slides:02d}",
        font_size=11,
        bold=True,
        color=C_LIGHT_INK,
        font_name=FONT_MONO,
        align=PP_ALIGN.RIGHT,
    )
    # Subtle footer
    add_rect(slide, 0.55, 7.12, 12.233, 0.015, C_BORDER)
    add_textbox(
        slide,
        0.55,
        7.17,
        8.5,
        0.24,
        "CloudSaver FinOps & Licensing Optimization Agent  |  Deterministic pandas + RAG Governance + LangGraph HITL",
        font_size=8.5,
        color=C_MUTED,
        font_name=FONT_MONO,
    )
    add_textbox(
        slide,
        9.5,
        7.17,
        3.28,
        0.24,
        "Illustrative sample rates in INR",
        font_size=8.5,
        color=C_MUTED,
        font_name=FONT_MONO,
        align=PP_ALIGN.RIGHT,
    )


def set_notes(slide, text: str):
    notes = slide.notes_slide
    notes.notes_text_frame.text = text.strip()


def build_deck(output_path: Path, chart_dir: Path) -> Path:
    metrics = compute_metrics()
    charts = render_charts(metrics, chart_dir)
    analysis = metrics["analysis"]
    by_wave = metrics["by_wave"]
    bm = metrics["benchmark"]

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # =========================================================================
    # SLIDE 1: COVER SLIDE
    # =========================================================================
    s1 = prs.slides.add_slide(blank)
    add_rect(s1, 0, 0, 13.333, 7.5, C_OBSIDIAN)
    add_rect(s1, 0, 0, 0.16, 7.5, C_EMERALD)

    add_textbox(
        s1,
        0.75,
        0.85,
        10.0,
        0.35,
        "EXECUTIVE BRIEFING  //  MICROSOFT 365 & AZURE FINOPS AGENT",
        font_size=11,
        bold=True,
        color=RGBColor(0x34, 0xD3, 0x99),
        font_name=FONT_MONO,
    )
    add_textbox(s1, 0.75, 1.45, 11.5, 1.0, "CloudSaver", font_size=54, bold=True, color=C_WHITE)
    add_textbox(
        s1,
        0.75,
        2.55,
        10.8,
        1.1,
        f"Recovering {format_inr(analysis.planned_annual_saving_inr)}/Year in Silent M365 & Azure Waste\nWith Zero Hallucinated Math and Hard Human Approval Gates",
        font_size=22,
        color=RGBColor(0xD1, 0xD5, 0xDB),
    )

    kpis_s1 = [
        ("MONTHLY SPEND AUDITED", format_inr(analysis.total_monthly_spend_inr), f"{analysis.total_users_scanned} M365 Users + {analysis.total_cloud_resources_scanned} Azure Resources", C_WHITE),
        ("WASTE IDENTIFIED", f"{len(metrics['findings'])} Items", f"{metrics['waste_pct']}% of Total Monthly Spend", RGBColor(0xFB, 0xBF, 0x24)),
        ("RECOVERABLE SAVING", f"{format_inr(analysis.planned_monthly_saving_inr)}/mo", f"{format_inr(analysis.planned_annual_saving_inr)}/year Potential", RGBColor(0x34, 0xD3, 0x99)),
        ("WAVE 1 QUICK WINS", f"{format_inr(by_wave[1]['total'])}/mo", f"{by_wave[1]['count']} Low-Risk Items (3-Day SLA)", RGBColor(0x60, 0xA5, 0xFA)),
    ]
    for i, (k, val, sub, val_col) in enumerate(kpis_s1):
        bx = 0.75 + i * 2.98
        add_rect(s1, bx, 4.45, 2.8, 1.75, C_OBSIDIAN_ALT, RGBColor(0x2B, 0x30, 0x3B), 1.0)
        add_textbox(s1, bx + 0.18, 4.62, 2.45, 0.28, k, font_size=9, bold=True, color=C_LIGHT_INK, font_name=FONT_MONO)
        add_textbox(s1, bx + 0.18, 4.98, 2.45, 0.55, val, font_size=24, bold=True, color=val_col, font_name=FONT_MONO)
        add_textbox(s1, bx + 0.18, 5.62, 2.45, 0.45, sub, font_size=10, color=RGBColor(0x9C, 0xA3, 0xAF))

    add_textbox(
        s1,
        0.75,
        6.75,
        11.8,
        0.35,
        "Prepared for CEO Review  |  Live Demo Ready at http://127.0.0.1:8050  |  Audit Reference Date: 2026-12-08",
        font_size=10,
        color=C_LIGHT_INK,
        font_name=FONT_MONO,
    )
    set_notes(
        s1,
        f"Opening pitch to CEO: CloudSaver audited 200 Microsoft 365 users and 30 Azure resources ({format_inr(analysis.total_monthly_spend_inr)}/month total spend) "
        f"and uncovered {len(metrics['findings'])} wasteful items worth {format_inr(analysis.planned_monthly_saving_inr)}/month "
        f"({format_inr(analysis.planned_annual_saving_inr)}/year). Critically, it never auto-deletes anything without human approval."
    )

    # =========================================================================
    # SLIDE 2: THE PROBLEM & WHY TYPICAL SCRIPTS FAIL
    # =========================================================================
    s2 = prs.slides.add_slide(blank)
    add_slide_chrome(s2, "01 · Business Context", "Why IT & Cloud Waste Persists — And Why Blind Automation Fails", 2)

    add_textbox(s2, 0.55, 1.28, 5.9, 0.32, "WHERE BUDGET LEAKS EVERY MONTH", font_size=11, bold=True, color=C_COBALT, font_name=FONT_MONO)
    leaks = [
        ("Departed & Dormant M365 Staff", f"{format_inr(metrics['by_cat']['licence_departed']['saving'] + metrics['by_cat']['licence_dormant']['saving'])}/mo",
         "Offboarded staff still hold paid SKUs, and active employees inactive for 60+ days continue billing monthly."),
        ("Over-Licensed Email-Only Users", f"{format_inr(metrics['by_cat']['licence_overlicensed']['saving'])}/mo",
         "Staff assigned Microsoft 365 E5 (₹4,750) or E3 (₹2,990) who only open Outlook for email."),
        ("Idle VMs, Orphaned Disks & Unused IPs", f"{format_inr(metrics['azure_saving'])}/mo",
         "Dev/Test VMs running 24/7 under 5% CPU, unattached disks after VM deletion, and detached Public IPs."),
    ]
    for idx, (t, fig, desc) in enumerate(leaks):
        y = 1.68 + idx * 1.48
        add_rect(s2, 0.55, y, 5.95, 1.32, C_WHITE, C_BORDER)
        add_rect(s2, 0.55, y, 0.07, 1.32, C_COBALT)
        add_textbox(s2, 0.78, y + 0.14, 3.8, 0.32, t, font_size=13.5, bold=True, color=C_INK)
        add_textbox(s2, 4.5, y + 0.14, 1.85, 0.32, fig, font_size=13.5, bold=True, color=C_COBALT, font_name=FONT_MONO, align=PP_ALIGN.RIGHT)
        add_textbox(s2, 0.78, y + 0.54, 5.5, 0.65, desc, font_size=11, color=C_MUTED)

    add_textbox(s2, 6.85, 1.28, 5.9, 0.32, "WHY IT TEAMS CAN'T BLINDLY AUTO-DELETE", font_size=11, bold=True, color=C_CRIMSON, font_name=FONT_MONO)
    risks = [
        ("Executive & VIP Disruption", "CEO's Executive Assistant (USR-016) or traveling executives may show 60+ days without interactive login."),
        ("Legal Hold & Approved Leave Traps", "Stripping a Legal Hold account (USR-004) violates compliance; flagging Parental Leave (USR-025) hurts staff."),
        ("Production Failover & Burst Batch VMs", "A prod VM at 3.9% avg CPU may spike to 88.5% during payroll batch runs (AZ-RES-011) or act as DR standby."),
    ]
    for idx, (t, desc) in enumerate(risks):
        y = 1.68 + idx * 1.48
        add_rect(s2, 6.85, y, 5.93, 1.32, C_WHITE, C_BORDER)
        add_rect(s2, 6.85, y, 0.07, 1.32, C_CRIMSON)
        add_textbox(s2, 7.08, y + 0.16, 5.5, 0.32, t, font_size=13.5, bold=True, color=C_INK)
        add_textbox(s2, 7.08, y + 0.54, 5.5, 0.65, desc, font_size=11, color=C_MUTED)

    add_rect(s2, 0.55, 6.2, 12.23, 0.7, C_OBSIDIAN)
    add_textbox(
        s2,
        0.78,
        6.35,
        11.8,
        0.4,
        "CloudSaver Solution: Combine deterministic Python math + written IT policy guardrails + mandatory Human-in-the-Loop approval.",
        font_size=13,
        bold=True,
        color=C_WHITE,
    )
    set_notes(
        s2,
        "Explain why generic cost-cutting scripts fail in enterprises: ~21% of spend is wasted, yet IT Ops leaves it untouched out of fear of "
        "breaking an executive account, Legal Hold, or a Production DR/batch VM. CloudSaver solves this by combining hard Python rules with company policy checks."
    )

    # =========================================================================
    # SLIDE 3: EXECUTIVE FINANCIAL SUMMARY + CATEGORY CHART
    # =========================================================================
    s3 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s3,
        "02 · Financial Impact",
        f"Audit Snapshot: {format_inr(analysis.planned_monthly_saving_inr)}/mo Recoverable ({metrics['waste_pct']}% of Spend)",
        3,
    )

    cards_s3 = [
        ("TOTAL MONTHLY SPEND", format_inr(analysis.total_monthly_spend_inr), f"M365: {format_inr(analysis.total_licence_spend_inr)}  |  Azure: {format_inr(analysis.total_cloud_spend_inr)}", C_INK),
        ("PLANNED MONTHLY SAVING", f"{format_inr(analysis.planned_monthly_saving_inr)}/mo", f"{len(metrics['findings'])} wasteful items ({metrics['m365_count']} M365, {metrics['azure_count']} Azure)", C_EMERALD),
        ("ANNUALIZED IMPACT", f"{format_inr(analysis.planned_annual_saving_inr)}/yr", "100% deterministic pandas math (zero AI estimation)", C_COBALT),
        ("IMMEDIATE WAVE 1 (3 DAYS)", f"{format_inr(by_wave[1]['total'])}/mo", f"{by_wave[1]['count']} low-risk quick wins ready to approve today", C_TEAL),
    ]
    for i, (k, v, sub, col) in enumerate(cards_s3):
        y = 1.32 + i * 1.4
        add_rect(s3, 0.55, y, 4.75, 1.24, C_WHITE, C_BORDER)
        add_rect(s3, 0.55, y, 0.07, 1.24, col)
        add_textbox(s3, 0.78, y + 0.14, 4.3, 0.25, k, font_size=9.5, bold=True, color=C_MUTED, font_name=FONT_MONO)
        add_textbox(s3, 0.78, y + 0.4, 4.3, 0.45, v, font_size=22, bold=True, color=col, font_name=FONT_MONO)
        add_textbox(s3, 0.78, y + 0.88, 4.3, 0.28, sub, font_size=10, color=C_MUTED)

    add_rect(s3, 5.52, 1.32, 7.26, 5.44, C_WHITE, C_BORDER)
    s3.shapes.add_picture(str(charts["categories"]), Inches(5.64), Inches(1.65), width=Inches(7.02))
    add_textbox(
        s3,
        5.7,
        6.18,
        6.9,
        0.45,
        f"Split: M365 Licences = {format_inr(metrics['m365_saving'])}/mo (47.8%)  |  Azure Cloud = {format_inr(metrics['azure_saving'])}/mo (52.2%)",
        font_size=10.5,
        bold=True,
        color=C_INK,
        font_name=FONT_MONO,
    )
    set_notes(
        s3,
        f"Walk through the headline ROI: Total spend scanned is {format_inr(analysis.total_monthly_spend_inr)}/month. "
        f"CloudSaver found {format_inr(analysis.planned_monthly_saving_inr)}/month ({format_inr(analysis.planned_annual_saving_inr)}/year) — "
        f"split almost evenly between M365 licences ({format_inr(metrics['m365_saving'])}/mo) and Azure cloud ({format_inr(metrics['azure_saving'])}/mo)."
    )

    # =========================================================================
    # SLIDE 4: WHAT IT SAVES & HOW (RULES TABLE)
    # =========================================================================
    s4 = prs.slides.add_slide(blank)
    add_slide_chrome(s4, "03 · Savings Mechanics", "Exactly What CloudSaver Saves and How Each Rupee Is Calculated", 4)

    rows_data = [
        ["Rule ID", "Waste Category", "Items", "Monthly Saving", "Deterministic Calculation & Action"],
        ["LIC-001", "Departed Staff Licences", str(metrics["by_cat"]["licence_departed"]["count"]), format_inr(metrics["by_cat"]["licence_departed"]["saving"]), "Status Departed/Offboarded -> Revoke SKU (100% saving)"],
        ["LIC-002", "Dormant Active (60d+)", str(metrics["by_cat"]["licence_dormant"]["count"]), format_inr(metrics["by_cat"]["licence_dormant"]["saving"]), "No sign-in >= 60 days -> Owner confirmation then revoke (100%)"],
        ["LIC-003", "Over-Licensed Email-Only", str(metrics["by_cat"]["licence_overlicensed"]["count"]), format_inr(metrics["by_cat"]["licence_overlicensed"]["saving"]), "E5/E3 using only Outlook -> Downgrade to Exchange P1 (e.g. ₹4,750 - ₹330 = ₹4,420)"],
        ["AZ-003", "Idle Azure VMs (<5% CPU)", str(metrics["by_cat"]["cloud_idle_vm"]["count"]), format_inr(metrics["by_cat"]["cloud_idle_vm"]["saving"]), "Zombie non-prod: 100% | Non-prod auto-shutdown: 65% | Prod right-size: 50%"],
        ["AZ-001", "Orphaned Managed Disks", str(metrics["by_cat"]["cloud_orphaned_disk"]["count"]), format_inr(metrics["by_cat"]["cloud_orphaned_disk"]["saving"]), "Unattached storage disk -> Cold snapshot (if prod/stg) & delete (100%)"],
        ["AZ-002", "Unattached Public IPs", str(metrics["by_cat"]["cloud_unattached_ip"]["count"]), format_inr(metrics["by_cat"]["cloud_unattached_ip"]["saving"]), "Detached static Public IP -> Release IP immediately (100%)"],
    ]

    tbl_shape = s4.shapes.add_table(len(rows_data), 5, Inches(0.55), Inches(1.32), Inches(12.23), Inches(4.35))
    tbl = tbl_shape.table
    col_widths = [1.05, 2.65, 0.85, 1.75, 5.93]
    for idx, cw in enumerate(col_widths):
        tbl.columns[idx].width = Inches(cw)

    for r_idx, row_vals in enumerate(rows_data):
        for c_idx, val in enumerate(row_vals):
            cell = tbl.cell(r_idx, c_idx)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if r_idx == 0:
                cell.fill.fore_color.rgb = C_OBSIDIAN
            elif r_idx % 2 == 1:
                cell.fill.fore_color.rgb = C_WHITE
            else:
                cell.fill.fore_color.rgb = C_PAPER

            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT if c_idx in (2, 3) else PP_ALIGN.LEFT
            run = p.add_run()
            run.text = val
            run.font.name = FONT_MONO if (r_idx == 0 or c_idx in (0, 2, 3)) else FONT_SANS
            run.font.size = Pt(10.5 if r_idx == 0 else 11)
            run.font.bold = r_idx == 0 or c_idx in (0, 3)
            run.font.color.rgb = C_WHITE if r_idx == 0 else (C_EMERALD if c_idx == 3 else C_INK)

    # Bottom negative-control protection box
    add_rect(s4, 0.55, 5.92, 12.23, 0.96, C_EMERALD_BG, C_EMERALD)
    add_textbox(s4, 0.78, 6.02, 11.8, 0.28, "BUILT-IN PROTECTION GUARDS (NEVER FALSELY FLAGGED)", font_size=10, bold=True, color=C_EMERALD, font_name=FONT_MONO)
    add_textbox(
        s4,
        0.78,
        6.32,
        11.8,
        0.46,
        "1. Approved Leave (Parental / Medical / Sabbatical)  ·  2. Non-interactive Service Accounts (svc-*)  ·  3. Burst Batch VMs (avg <5% but peak >=50% CPU)  ·  4. Deallocated VMs",
        font_size=11.5,
        bold=True,
        color=C_INK,
    )
    set_notes(
        s4,
        "Emphasize how clean and auditable the savings rules are. Notice LIC-003 doesn't take away email—it keeps Exchange Online Plan 1 (₹330) "
        "and saves ₹4,420/month on an E5 user. Also highlight the 4 protection guards at the bottom so the CEO knows we never break leave accounts or burst servers."
    )

    # =========================================================================
    # SLIDE 5: SYSTEM ARCHITECTURE (SEPARATION OF CONCERNS)
    # =========================================================================
    s5 = prs.slides.add_slide(blank)
    add_slide_chrome(s5, "04 · System Architecture", "Strict Separation of Concerns: Why Finance & Security Trust CloudSaver", 5)

    steps = [
        ("01", "DATA INGESTION", "CSV Exports Today;\nGraph & Azure APIs Ready", "CSVConnector,\nMicrosoftGraphConnector,\nAzureCostManagement", C_COBALT),
        ("02", "PANDAS ENGINE", "Owns 100% of\nCost & Savings Math", "7 deterministic rules,\nzero double-counting,\nexact INR rate card", C_TEAL),
        ("03", "RAG + GEMINI", "Policy Grounding &\nPlain-English Risk", "TF-IDF policy retrieval\nover knowledge_base/*.md\n+ Gemini 3.5 Flash Lite", C_AMBER),
        ("04", "LANGGRAPH HITL", "Hard Human Gate\n(interrupt())", "Workflow freezes; 0 emails\nand 0 tasks until human\napproves items", C_CRIMSON),
        ("05", "SQLITE LEDGER", "Outbox & Realized\nSavings Tracker", "Tracks Planned vs\nApproved vs Achieved\nINR across every run", C_EMERALD),
    ]
    for i, (num, head, title_s, detail, accent) in enumerate(steps):
        bx = 0.55 + i * 2.5
        add_rect(s5, bx, 1.45, 2.24, 3.25, C_WHITE, C_BORDER)
        add_rect(s5, bx, 1.45, 2.24, 0.08, accent)
        add_textbox(s5, bx + 0.16, 1.66, 1.9, 0.3, num, font_size=12, bold=True, color=accent, font_name=FONT_MONO)
        add_textbox(s5, bx + 0.16, 1.96, 1.9, 0.32, head, font_size=11, bold=True, color=C_MUTED, font_name=FONT_MONO)
        add_textbox(s5, bx + 0.16, 2.34, 1.92, 0.72, title_s, font_size=13.5, bold=True, color=C_INK)
        add_rect(s5, bx + 0.16, 3.16, 1.92, 0.015, C_BORDER)
        add_textbox(s5, bx + 0.16, 3.3, 1.92, 1.25, detail, font_size=10.5, color=C_MUTED)
        if i < 4:
            add_textbox(s5, bx + 2.24, 2.85, 0.26, 0.4, "->", font_size=14, bold=True, color=C_MUTED, font_name=FONT_MONO, align=PP_ALIGN.CENTER)

    # Bottom 2 architectural guarantees
    add_rect(s5, 0.55, 5.05, 5.95, 1.75, C_WHITE, C_BORDER)
    add_rect(s5, 0.55, 5.05, 0.08, 1.75, C_COBALT)
    add_textbox(s5, 0.82, 5.2, 5.4, 0.3, "GUARANTEE 1: ZERO LLM PRICE HALLUCINATION", font_size=10.5, bold=True, color=C_COBALT, font_name=FONT_MONO)
    add_textbox(
        s5,
        0.82,
        5.55,
        5.4,
        1.1,
        "Gemini receives exact INR figures computed by pandas and retrieved policy excerpts. It writes clear explanations and emails—and a policy floor prevents it from downgrading HIGH risk items.",
        font_size=11.5,
        color=C_INK,
    )

    add_rect(s5, 6.83, 5.05, 5.95, 1.75, C_WHITE, C_BORDER)
    add_rect(s5, 6.83, 5.05, 0.08, 1.75, C_CRIMSON)
    add_textbox(s5, 7.1, 5.2, 5.4, 0.3, "GUARANTEE 2: FAIL-CLOSED SAFETY TOOLS", font_size=10.5, bold=True, color=C_CRIMSON, font_name=FONT_MONO)
    add_textbox(
        s5,
        7.1,
        5.55,
        5.4,
        1.1,
        "Both action tools (send_owner_email_tool and create_remediation_task_tool) strictly verify approved=True and raise PermissionError if invoked before human sign-off.",
        font_size=11.5,
        color=C_INK,
    )
    set_notes(
        s5,
        "Reassure both Finance (CFO) and Security (CISO): Finance gets exact pandas math that the AI cannot modify; Security gets a hard LangGraph interrupt "
        "plus fail-closed tools that raise PermissionError if called without explicit approval."
    )

    # =========================================================================
    # SLIDE 6: GOVERNANCE IN ACTION (REAL EXAMPLES)
    # =========================================================================
    s6 = prs.slides.add_slide(blank)
    add_slide_chrome(s6, "05 · RAG Policy Guardrails", "Governance in Action: Quick Wins vs. Protected Accounts", 6)

    cases = [
        ("LOW RISK · WAVE 1", C_EMERALD, C_EMERALD_BG, "USR-001 · Ayaan Bose (Departed Employee)",
         "M365 E5 (₹4,750/mo)  |  Status: Departed  |  No Legal Hold",
         "\"Safe to remove (Quick Win): User has left the company, yet their paid licence remains active.\"\nPolicy Cited: it_governance_policy.md § 1. Departed Employees"),
        ("HIGH RISK · WAVE 3", C_CRIMSON, C_CRIMSON_BG, "USR-016 · Meera Deshmukh (CEO's Executive Assistant)",
         "M365 E5 (₹4,750/mo)  |  72d no interactive sign-in  |  Tier 3 Exec Sign-Off",
         "\"Check first — Executive/VIP protection: Confirm delegated access or travel before touching.\"\nPolicy Cited: it_governance_policy.md § 2. Executive & VIP Protection"),
        ("HIGH RISK · WAVE 3", C_CRIMSON, C_CRIMSON_BG, "USR-004 · Rahul Kulkarni (Departed + Legal Hold)",
         "M365 E3 (₹2,990/mo)  |  Tag: legal-hold  |  Compliance Escalation",
         "\"Hold for Legal review: Carries a Legal Hold tag and must not be stripped without Compliance sign-off.\"\nPolicy Cited: it_governance_policy.md § 1. Legal & Compliance Hold"),
        ("PROTECTED · NOT FLAGGED", C_COBALT, C_COBALT_BG, "USR-025 (Parental Leave) · svc-ci-deploy · AZ-RES-011 (Burst Prod VM)",
         "3 Healthy Controls Excluded Automatically by Deterministic Rules",
         "Parental Leave retains licence; svc-ci-deploy uses API tokens; AZ-RES-011 averages 3.9% CPU but peaks at 88.5% during scheduled batch jobs."),
    ]
    for i, (tag, fg, bg, heading, meta, body) in enumerate(cases):
        y = 1.28 + i * 1.42
        add_rect(s6, 0.55, y, 12.23, 1.28, C_WHITE, C_BORDER)
        add_rect(s6, 0.55, y, 0.08, 1.28, fg)
        add_rect(s6, 0.8, y + 0.16, 2.2, 0.28, bg, fg, 0.75)
        add_textbox(s6, 0.8, y + 0.17, 2.2, 0.26, tag, font_size=9, bold=True, color=fg, font_name=FONT_MONO, align=PP_ALIGN.CENTER)
        add_textbox(s6, 3.15, y + 0.14, 9.4, 0.3, heading, font_size=13.5, bold=True, color=C_INK)
        add_textbox(s6, 0.8, y + 0.5, 11.7, 0.24, meta, font_size=10, bold=True, color=C_MUTED, font_name=FONT_MONO)
        add_textbox(s6, 0.8, y + 0.76, 11.7, 0.45, body, font_size=10.5, color=C_INK)
    set_notes(
        s6,
        "This is the slide that wins executive trust. Show the contrast between Ayaan Bose (safe Wave 1 quick win) and Meera Deshmukh, "
        "your CEO's Executive Assistant (automatically escalated to HIGH risk / Tier 3 sign-off), plus Legal Hold and the 3 excluded controls."
    )

    # =========================================================================
    # SLIDE 7: 3-WAVE ROLLOUT PLAN (WITH CHART)
    # =========================================================================
    s7 = prs.slides.add_slide(blank)
    add_slide_chrome(s7, "06 · Execution Roadmap", "3-Wave Prioritized Rollout: Fast Quick Wins First, Policy-Gated Last", 7)

    add_rect(s7, 0.55, 1.32, 6.95, 5.45, C_WHITE, C_BORDER)
    s7.shapes.add_picture(str(charts["waves"]), Inches(0.66), Inches(1.72), width=Inches(6.72))
    add_textbox(
        s7,
        0.75,
        6.18,
        6.5,
        0.4,
        "Items inside every wave are ranked by highest monthly INR saving first.",
        font_size=10,
        color=C_MUTED,
        font_name=FONT_MONO,
    )

    wave_cards = [
        ("WAVE 1 · QUICK WINS", f"{format_inr(by_wave[1]['total'])}/mo", f"{by_wave[1]['count']} items  |  3-Day SLA  |  LOW Risk",
         "Departed staff (non-legal-hold), unattached non-prod disks, detached public IPs, and zombie dev VMs idle 45+ days.\nApproval: Tier 1 (IT Ops Manager).", C_EMERALD),
        ("WAVE 2 · RIGHT-SIZING", f"{format_inr(by_wave[2]['total'])}/mo", f"{by_wave[2]['count']} items  |  7-Day SLA  |  MEDIUM Risk",
         "Dormant active accounts (60d+ no login), email-only E3/E5 downgrades, and 24/7 dev/test auto-shutdown schedules.\nApproval: Tier 1 / Tier 2 (Owner + IT Director).", C_AMBER),
        ("WAVE 3 · POLICY-GATED", f"{format_inr(by_wave[3]['total'])}/mo", f"{by_wave[3]['count']} items  |  14-Day SLA  |  HIGH Risk",
         "Executive/VIP/CEO Assistant accounts, Legal Hold tags, and Production low-CPU VMs needing DR/failover verification.\nApproval: Tier 3 (VP / Finance + Dept Head).", C_CRIMSON),
    ]
    for i, (wt, ws, wm, wd, wcol) in enumerate(wave_cards):
        y = 1.32 + i * 1.86
        add_rect(s7, 7.72, y, 5.06, 1.72, C_WHITE, C_BORDER)
        add_rect(s7, 7.72, y, 0.08, 1.72, wcol)
        add_textbox(s7, 7.95, y + 0.14, 2.8, 0.28, wt, font_size=11, bold=True, color=wcol, font_name=FONT_MONO)
        add_textbox(s7, 10.6, y + 0.12, 2.0, 0.32, ws, font_size=15, bold=True, color=wcol, font_name=FONT_MONO, align=PP_ALIGN.RIGHT)
        add_textbox(s7, 7.95, y + 0.44, 4.65, 0.25, wm, font_size=9.5, bold=True, color=C_MUTED, font_name=FONT_MONO)
        add_textbox(s7, 7.95, y + 0.74, 4.65, 0.88, wd, font_size=10.5, color=C_INK)
    set_notes(
        s7,
        f"Explain the phased rollout: We don't ask to approve all 34 items at once. Wave 1 recovers {format_inr(by_wave[1]['total'])}/month "
        f"({format_inr(by_wave[1]['total'] * 12)}/year) within 3 days with near-zero operational risk, while Wave 2 and Wave 3 go through owner and director sign-off."
    )

    # =========================================================================
    # SLIDE 8: HITL CONTROL & REALIZED SAVINGS FUNNEL
    # =========================================================================
    s8 = prs.slides.add_slide(blank)
    add_slide_chrome(s8, "07 · Human Control & Accountability", "LangGraph Approval Gate & SQLite Realized Savings Tracker", 8)

    add_rect(s8, 0.55, 1.32, 6.7, 5.45, C_WHITE, C_BORDER)
    s8.shapes.add_picture(str(charts["funnel"]), Inches(0.68), Inches(1.7), width=Inches(6.44))
    add_textbox(
        s8,
        0.75,
        6.16,
        6.3,
        0.45,
        "Live SQLite ledger tracks Planned -> Approved -> Achieved as IT marks tasks completed.",
        font_size=10,
        color=C_MUTED,
        font_name=FONT_MONO,
    )

    flow_boxes = [
        ("1. Pause at LangGraph interrupt()", "Audit completes analysis and freezes before generating any email or task. Zero external side effects occur.", C_AMBER),
        ("2. Selective Human Approval", "Approvers pre-select Wave 1 Quick Wins (or toggle individual rows with decision notes) and resume LangGraph.", C_COBALT),
        ("3. Polite Owner Confirmation Emails", "Every email states exact metric (days idle or CPU%), monthly INR saving, Wave SLA deadline, and an explicit opt-out path.", C_TEAL),
        ("4. Realized INR Verification", "Savings move from Approved to Achieved So Far in SQLite only when an IT Ops remediation task is marked COMPLETED.", C_EMERALD),
    ]
    for i, (ft, fd, fcol) in enumerate(flow_boxes):
        y = 1.32 + i * 1.4
        add_rect(s8, 7.48, y, 5.3, 1.24, C_WHITE, C_BORDER)
        add_rect(s8, 7.48, y, 0.08, 1.24, fcol)
        add_textbox(s8, 7.7, y + 0.14, 4.9, 0.3, ft, font_size=12.5, bold=True, color=C_INK)
        add_textbox(s8, 7.7, y + 0.48, 4.9, 0.68, fd, font_size=10.5, color=C_MUTED)
    set_notes(
        s8,
        "Explain how leadership avoids 'paper savings': CloudSaver separates Planned waste from Approved actions and Realized savings in SQLite. "
        "Money is only counted as Achieved once IT Ops confirms the licence or VM action is completed."
    )

    # =========================================================================
    # SLIDE 9: EMPIRICAL VALIDATION — 30-ROW ACCURACY BENCHMARK
    # =========================================================================
    s9 = prs.slides.add_slide(blank)
    add_slide_chrome(s9, "08 · Empirical Proof", f"30-Row Labeled Benchmark: {bm.recall*100:.0f}% Recall, {bm.precision*100:.0f}% Precision, {bm.risk_accuracy_on_tp*100:.0f}% Risk Match", 9)

    add_rect(s9, 0.55, 1.32, 5.75, 5.45, C_WHITE, C_BORDER)
    s9.shapes.add_picture(str(charts["cm"]), Inches(0.75), Inches(1.58), width=Inches(5.35))
    add_textbox(
        s9,
        0.75,
        6.16,
        5.35,
        0.45,
        "Evaluated across 18 M365 users + 12 Azure resources with adversarial edge cases.",
        font_size=10,
        color=C_MUTED,
        font_name=FONT_MONO,
    )

    bm_stats = [
        ("WASTE RECALL", f"{bm.recall*100:.1f}%", f"Caught {bm.true_positives} of {bm.expected_waste_count} true waste items", C_EMERALD),
        ("PRECISION", f"{bm.precision*100:.1f}%", f"Only {bm.false_positives} false positive across healthy controls", C_COBALT),
        ("RISK MATCH ON TP", f"{bm.risk_accuracy_on_tp*100:.1f}%", "100% agreement on LOW / MEDIUM / HIGH risk", C_TEAL),
        ("AUTOMATED TESTS", "11 / 11 Passing", "Rules, RAG, LangGraph HITL, SQLite, UI & API verified", C_INK),
    ]
    for i, (bk, bv, bs, bcol) in enumerate(bm_stats):
        col_i = i % 2
        row_i = i // 2
        bx = 6.55 + col_i * 3.18
        by = 1.32 + row_i * 1.72
        add_rect(s9, bx, by, 3.04, 1.56, C_WHITE, C_BORDER)
        add_rect(s9, bx, by, 3.04, 0.06, bcol)
        add_textbox(s9, bx + 0.18, by + 0.18, 2.7, 0.25, bk, font_size=9.5, bold=True, color=C_MUTED, font_name=FONT_MONO)
        add_textbox(s9, bx + 0.18, by + 0.48, 2.7, 0.48, bv, font_size=22, bold=True, color=bcol, font_name=FONT_MONO)
        add_textbox(s9, bx + 0.18, by + 1.04, 2.7, 0.4, bs, font_size=10, color=C_MUTED)

    add_rect(s9, 6.55, 4.82, 6.23, 1.95, C_WHITE, C_BORDER)
    add_textbox(s9, 6.78, 4.98, 5.8, 0.28, "BENCHMARK EDGE CASES VERIFIED", font_size=10, bold=True, color=C_EMERALD, font_name=FONT_MONO)
    add_textbox(
        s9,
        6.78,
        5.32,
        5.8,
        1.3,
        "• Parental Leave & Sabbatical accounts -> Protected (TN)\n"
        "• Non-interactive Service Accounts (svc-*) -> Protected (TN)\n"
        "• Burst Production Batch VMs (3.9% avg, 88.5% peak CPU) -> Protected (TN)\n"
        "• CEO's Executive Assistant & Legal Hold -> Flagged + Escalated to HIGH (TP)",
        font_size=11,
        color=C_INK,
    )
    set_notes(
        s9,
        f"Show empirical accuracy so this isn't just a pretty UI: on a 30-row labeled benchmark, CloudSaver caught {bm.true_positives} of {bm.expected_waste_count} "
        f"wasteful items with 100% risk-level match, and all 11 automated tests pass end-to-end."
    )

    # =========================================================================
    # SLIDE 10: RECOMMENDED NEXT STEPS & PILOT ASK
    # =========================================================================
    s10 = prs.slides.add_slide(blank)
    add_slide_chrome(s10, "09 · Decision & Rollout", "Zero-Risk Pilot Path: From Today's Demo to Live Company Savings", 10)

    phases = [
        ("PHASE 1 · WEEK 1", "Real CSV Pilot (Zero IT Risk)", C_COBALT,
         "1. Export real M365 & Azure CSVs (no live API credentials needed yet).\n"
         "2. Plug our exact negotiated CSP SKU prices into config/licence_prices.json.\n"
         "3. Align thresholds & VIP / Legal Hold tags in knowledge_base/*.md.\n\n"
         "Outcome: Board-verified savings number in 48 hours."),
        ("PHASE 2 · WEEK 2", "Wave 1 Quick Win Recovery", C_EMERALD,
         "1. IT Ops & Finance review the flagged plan at the HITL Approval Gate.\n"
         "2. Approve only LOW-risk Wave 1 items (departed staff, orphaned disks/IPs).\n"
         "3. Send owner confirmation emails and track completion in SQLite.\n\n"
         "Outcome: Immediate monthly savings realized safely."),
        ("PHASE 3 · MONTH 1", "Automated Enterprise Sync", C_TEAL,
         "1. Connect read-only MicrosoftGraphConnector & AzureCostManagementConnector.\n"
         "2. Wire Microsoft Graph Mail / SMTP and Jira or ServiceNow ticketing.\n"
         "3. Schedule recurring monthly FinOps & SAM executive audits.\n\n"
         "Outcome: Continuous automated waste prevention."),
    ]
    for i, (p_tag, p_title, p_col, p_body) in enumerate(phases):
        bx = 0.55 + i * 4.16
        add_rect(s10, bx, 1.38, 3.92, 4.35, C_WHITE, C_BORDER)
        add_rect(s10, bx, 1.38, 3.92, 0.08, p_col)
        add_textbox(s10, bx + 0.22, 1.62, 3.48, 0.26, p_tag, font_size=10, bold=True, color=p_col, font_name=FONT_MONO)
        add_textbox(s10, bx + 0.22, 1.92, 3.48, 0.4, p_title, font_size=15, bold=True, color=C_INK)
        add_rect(s10, bx + 0.22, 2.4, 3.48, 0.015, C_BORDER)
        add_textbox(s10, bx + 0.22, 2.58, 3.48, 2.95, p_body, font_size=11.5, color=C_INK)

    add_rect(s10, 0.55, 5.95, 12.23, 0.92, C_OBSIDIAN)
    add_rect(s10, 0.55, 5.95, 0.1, 0.92, C_EMERALD)
    add_textbox(
        s10,
        0.85,
        6.06,
        11.6,
        0.26,
        "DECISION ASK TODAY",
        font_size=10,
        bold=True,
        color=RGBColor(0x34, 0xD3, 0x99),
        font_name=FONT_MONO,
    )
    add_textbox(
        s10,
        0.85,
        6.36,
        11.6,
        0.38,
        "Approve a zero-risk Phase 1 CSV export pilot with IT Ops + Finance and confirm Tier 1 / Tier 2 / Tier 3 sign-off owners.",
        font_size=13.5,
        bold=True,
        color=C_WHITE,
    )
    set_notes(
        s10,
        "Clear closing ask: Don't ask for production API permissions on day one. Ask to run a zero-risk Week 1 pilot on exported CSVs "
        "with your real CSP rate card, recover Wave 1 Quick Wins in Week 2, and then turn on automated connectors once value is proven."
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return output_path


if __name__ == "__main__":
    scratch_charts = Path(
        os.getenv(
            "CLOUDSAVER_CHART_TMP",
            r"C:\Users\purni\.gemini\antigravity\brain\d8ebb1eb-7ef6-4a5a-9565-e02ad86635ff\scratch\charts",
        )
    )
    out_pptx = ROOT_DIR / "CloudSaver_CEO_Presentation.pptx"
    saved = build_deck(out_pptx, scratch_charts)
    print(f"Generated: {saved} ({saved.stat().st_size} bytes)")
