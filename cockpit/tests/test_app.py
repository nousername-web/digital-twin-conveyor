import os
import time
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def fresh_app():
    os.environ["TELEMETRY_MODE"] = "mock"
    os.environ["API_MODE"] = "mock"
    os.environ["SIMULATOR_PROFILE"] = "standard"
    os.environ["ASSET_ID"] = "conveyor2_drive"
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    return at


def test_app_starts_in_mock_mode_without_error():
    at = fresh_app()
    assert not at.exception
    assert any("Données synthétiques" in m.value for m in at.markdown)  # bandeau permanent
    options = at.sidebar.selectbox(key="sel_scenario").options
    assert [o[:2] for o in options] == ["S0", "S1", "S2"]  # S3 masqué par défaut


def test_start_button_sends_the_command_from_the_sheet():
    at = fresh_app()
    at.sidebar.selectbox(key="sel_scenario").select("S1")
    at.button(key="btn_start").click().run()
    assert not at.exception
    assert any("mock" in s.value for s in at.sidebar.success)
    assert any('"scenario_id": "S1"' in c.value and '"seed": 42' in c.value for c in at.sidebar.code)


def test_stop_and_reset_buttons():
    at = fresh_app()
    at.button(key="btn_stop").click().run()
    assert not at.exception
    at.button(key="btn_reset").click().run()
    assert not at.exception
    assert any('"command": "reset"' in c.value for c in at.sidebar.code)


def test_diagnostic_button_shows_a_pending_state_then_a_result():
    at = fresh_app()
    at.button(key="btn_diag").click().run()
    assert not at.exception
    assert at.session_state["pending"] is not None  # requête partie en arrière-plan
    deadline = time.time() + 10
    while at.session_state["pending"] is not None and time.time() < deadline:
        time.sleep(0.3)
        at.run()
    assert at.session_state["last_outcome"] is not None
    assert len(at.session_state["history"]) == 1
