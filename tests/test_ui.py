"""Headless Streamlit UI smoke test using streamlit.testing.v1.AppTest."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_streamlit_dashboard_analyze_and_execute(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CLOUDSAVER_DB_PATH", str(tmp_path / "ui_test.db"))
    monkeypatch.setenv("CLOUDSAVER_LLM_MODE", "offline")

    at = AppTest.from_file("app.py", default_timeout=20).run()
    assert not at.exception

    # Click Analyze Spend & Build Plan button in sidebar
    analyze_btn = [b for b in at.sidebar.button if "Analyze" in b.label][0]
    analyze_btn.click().run()
    assert not at.exception

    # Verify KPI metrics rendered with expected 34 items
    metric_values = [m.value for m in at.metric]
    assert "34 items" in metric_values

    # Click Pre-Select Wave 1 Quick Wins Only
    wave1_btn = [b for b in at.button if "Pre-Select Wave 1" in b.label][0]
    wave1_btn.click().run()
    assert not at.exception

    # Click Approve Selected & Execute Actions
    exec_btn = [b for b in at.button if "Approve Selected & Execute" in b.label][0]
    exec_btn.click().run()
    assert not at.exception

    # Verify emails & tasks were created after approval
    assert len(at.session_state["emails"]) == 15
    assert len(at.session_state["tasks"]) == 15
