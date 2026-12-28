import inspect
import json
from pathlib import Path

import pytest
import requests

import mock_api
from api_client import RealApiClient, build_request_payload, user_message
from mock_api import MockApiClient
from telemetry import MockTelemetrySource, build_command

MOCKS = Path(__file__).parent.parent / "mocks"


class FakeResponse:
    def __init__(self, status, body=None, raises=False):
        self.status_code, self._body, self._raises = status, body, raises

    def json(self):
        if self._raises:
            raise ValueError("not json")
        return self._body


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json, timeout))
        if self.error:
            raise self.error
        return self.response

    def get(self, url, timeout=None):
        if self.error:
            raise self.error
        return self.response


def client(session):
    return RealApiClient("http://api:8000/", "conveyor2_drive", 5, 40, session=session)


def good_body():
    return json.loads((MOCKS / "diag_s1_bearing.json").read_text(encoding="utf-8"))


def test_request_never_contains_scenario_id():
    payload = build_request_payload("conveyor2_drive", 5)
    assert payload == {"asset_id": "conveyor2_drive", "window_minutes": 5}
    session = FakeSession(FakeResponse(200, good_body()))
    client(session).diagnose([object()])
    url, sent, timeout = session.calls[0]
    assert url == "http://api:8000/api/v1/diagnostics"
    assert "scenario_id" not in sent and timeout == 40


def test_ok_response():
    outcome = client(FakeSession(FakeResponse(200, good_body()))).diagnose()
    assert outcome.ok and outcome.diagnostic.status == "WARNING"


@pytest.mark.parametrize("status,kind", [
    (400, "invalid_request"), (404, "no_data"), (422, "insufficient_data"),
    (503, "unavailable"), (500, "internal"), (502, "unexpected"),
])
def test_http_errors_are_classified(status, kind):
    body = {"code": "X", "message": "m", "request_id": "r1", "data_quality": {"warnings": ["w"]}}
    outcome = client(FakeSession(FakeResponse(status, body))).diagnose()
    assert not outcome.ok and outcome.kind == kind
    assert outcome.request_id == "r1" and outcome.warnings == ["w"] and outcome.code == "X"
    assert user_message(outcome, 40)


def test_error_body_shapes_are_read_tolerantly():
    nested = client(FakeSession(FakeResponse(500, {"error": {"code": "DIAGNOSTIC_ERROR", "correlation_id": "c9"}}))).diagnose()
    assert nested.code == "DIAGNOSTIC_ERROR" and nested.request_id == "c9"
    fastapi = client(FakeSession(FakeResponse(503, {"detail": "down"}))).diagnose()
    assert fastapi.message == "down"
    empty = client(FakeSession(FakeResponse(500, None, raises=True))).diagnose()
    assert empty.kind == "internal"


def test_timeout_network_and_bad_payload():
    assert client(FakeSession(error=requests.Timeout())).diagnose().kind == "timeout"
    assert client(FakeSession(error=requests.ConnectionError("boom"))).diagnose().kind == "network"
    bad = good_body()
    del bad["status"]
    assert client(FakeSession(FakeResponse(200, bad))).diagnose().kind == "bad_response"
    assert client(FakeSession(FakeResponse(200, None, raises=True))).diagnose().kind == "bad_response"


def test_health():
    ok = FakeResponse(200, {"status": "ok", "service": "diagnostic-ai", "version": "1.0"})
    assert client(FakeSession(ok)).health() == (True, "diagnostic-ai v1.0")
    assert client(FakeSession(error=requests.ConnectionError())).health()[0] is False


# --- client simulé : il ne voit que des mesures, jamais le scénario -------------------- #
def fake_samples(scenario, seconds, onset=0, ramp=60):
    t = [1_000_000.0]
    src = MockTelemetrySource(clock=lambda: t[0])
    src.poll()
    if scenario:
        src.send(build_command("start", scenario, onset, ramp, 42))
    for _ in range(seconds):
        t[0] += 1
        src.poll()
    return src.samples(last_seconds=300)


def fast_client():
    return MockApiClient(latency_s=0)


def test_mock_client_has_no_way_to_receive_a_scenario():
    params = inspect.signature(MockApiClient.diagnose).parameters
    assert "scenario_id" not in params and "scenario" not in params
    assert "scenario_id" not in inspect.getsource(mock_api.classify_window)


@pytest.mark.parametrize("scenario,expected_cause", [
    (None, "No fault detected from available data"),
    ("S1", "Possible bearing deterioration"),
    ("S2", "Possible temperature sensor drift"),
])
def test_mock_client_infers_the_verdict_from_data_only(scenario, expected_cause):
    outcome = fast_client().diagnose(fake_samples(scenario, 240))
    assert outcome.ok and outcome.diagnostic.diagnosis.likely_cause == expected_cause


def test_s2_mock_diagnosis_does_not_recommend_stopping_the_machine():
    outcome = fast_client().diagnose(fake_samples("S2", 240))
    text = " ".join(outcome.diagnostic.recommended_actions).lower()
    assert "stop" not in text and "shut" not in text and "sensor" in text
    assert outcome.diagnostic.status == "WARNING"


def test_mock_client_dynamic_fields_are_filled_from_data():
    outcome = fast_client().diagnose(fake_samples("S1", 240))
    vib = next(e for e in outcome.diagnostic.evidence if e.signal == "vibration_rms")
    assert vib.latest_value > 4.5 and vib.baseline == 1.8 and vib.unit == "mm/s RMS"
    assert outcome.diagnostic.data_quality.overall_coverage_pct == 100.0


def test_too_little_data_gives_422():
    outcome = fast_client().diagnose(fake_samples(None, 20))
    assert not outcome.ok and outcome.kind == "insufficient_data" and outcome.warnings


def test_missing_critical_signal_gives_422_not_a_confident_diagnosis():
    t = [1_000_000.0]
    src = MockTelemetrySource(clock=lambda: t[0])
    src.poll()
    src.dropped_signals = {"motor_temp"}
    for _ in range(120):
        t[0] += 1
        src.poll()
    outcome = fast_client().diagnose(src.samples(last_seconds=300))
    assert outcome.kind == "insufficient_data" and "motor_temp" in outcome.warnings[0]


def test_missing_current_lowers_confidence():
    t = [1_000_000.0]
    src = MockTelemetrySource(clock=lambda: t[0])
    src.poll()
    src.send(build_command("start", "S1", 0, 60, 42))
    src.dropped_signals = {"motor_current"}
    for _ in range(240):
        t[0] += 1
        src.poll()
    outcome = fast_client().diagnose(src.samples(last_seconds=300))
    assert outcome.ok and outcome.diagnostic.diagnosis.confidence == "LOW"
    assert any("motor_current" in w for w in outcome.diagnostic.data_quality.warnings)


@pytest.mark.parametrize("forced,kind", [
    ("400", "invalid_request"), ("404", "no_data"), ("422", "insufficient_data"),
    ("503", "unavailable"), ("500", "internal"), ("timeout", "timeout"),
])
def test_forced_errors(forced, kind):
    c = fast_client()
    c.forced = forced
    outcome = c.diagnose(fake_samples(None, 100))
    assert not outcome.ok and outcome.kind == kind


def test_forced_unknown_is_a_valid_200():
    c = fast_client()
    c.forced = "unknown"
    outcome = c.diagnose(fake_samples(None, 100))
    assert outcome.ok and outcome.diagnostic.status == "UNKNOWN" and outcome.diagnostic.diagnosis.confidence == "LOW"
