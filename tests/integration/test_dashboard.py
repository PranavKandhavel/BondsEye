"""Smoke test: the dashboard runs end to end and reacts to an assumption change."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).parents[2] / "app" / "dashboard.py"


def test_dashboard_runs_and_shows_disclaimer() -> None:
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    assert at.title[0].value == "Debt Wall Radar"
    assert any("Not a credit rating" in i.value for i in at.info)
    assert any("Fictional data" in w.value for w in at.warning)


def test_spread_slider_change_reruns_without_error() -> None:
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    at.sidebar.slider(key="base_spread").set_value(2000).run()
    assert not at.exception
