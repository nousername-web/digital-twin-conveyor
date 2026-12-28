import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

import pytest

from telemetry import (
    BASELINES, NOISE_SD, SIGNALS, MockTelemetrySource, MqttTelemetrySource, build_bloc_a_command,
    build_command, parse_telemetry_message,
)

MOCKS = Path(__file__).parent.parent / "mocks"


class FakeClock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def run(source, clock, seconds):
    for _ in range(seconds):
        clock.t += 1
        source.poll()


def tail_mean(source, signal, n=20):
    return statistics.mean(s.values[signal] for s in source.samples()[-n:])


def make(seed_cmd=None, onset=30, ramp=180):
    clock = FakeClock()
    src = MockTelemetrySource(clock=clock)
    src.poll()
    if seed_cmd:
        src.send(build_command("start", seed_cmd, onset, ramp, 42))
    return src, clock


def test_s0_stays_in_the_normal_envelope():
    src, clock = make()
    run(src, clock, 300)
    for name in SIGNALS:
        values = [s.values[name] for s in src.samples()]
        assert abs(statistics.mean(values) - BASELINES[name]) < 4 * NOISE_SD[name]
        assert all(abs(v - BASELINES[name]) < 6 * NOISE_SD[name] for v in values)


def test_s1_reaches_the_plateau_values_of_the_sheet():
    src, clock = make("S1")
    run(src, clock, 30 + 180 + 40)
    assert tail_mean(src, "vibration_rms") == pytest.approx(5.4, abs=0.15)
    assert tail_mean(src, "motor_temp") == pytest.approx(67.0, abs=0.4)
    assert tail_mean(src, "motor_current") == pytest.approx(4.8, abs=0.1)
    assert tail_mean(src, "belt_speed") == pytest.approx(0.50, abs=0.01)
    assert tail_mean(src, "throughput") == pytest.approx(120.0, abs=2.0)


def test_s2_only_the_measured_temperature_drifts():
    src, clock = make("S2")
    run(src, clock, 30 + 180 + 40)
    assert tail_mean(src, "motor_temp") == pytest.approx(73.0, abs=0.4)
    for name in ("vibration_rms", "motor_current", "belt_speed", "throughput"):
        assert tail_mean(src, name) == pytest.approx(BASELINES[name], abs=4 * NOISE_SD[name])


def test_nothing_changes_before_the_onset_delay():
    src, clock = make("S1", onset=30)
    run(src, clock, 25)
    assert abs(tail_mean(src, "vibration_rms", 10) - 1.8) < 0.2


def test_same_seed_gives_identical_replay():
    runs = []
    for _ in range(2):
        src, clock = make("S1")
        run(src, clock, 120)
        runs.append([s.values["vibration_rms"] for s in src.samples()])
    assert runs[0] == runs[1]


def test_seq_increases_by_one_and_timestamps_are_one_second_apart():
    src, clock = make()
    run(src, clock, 20)
    samples = src.samples()
    assert [b.seq - a.seq for a, b in zip(samples, samples[1:])] == [1] * (len(samples) - 1)
    assert all((b.timestamp - a.timestamp).total_seconds() == 1 for a, b in zip(samples, samples[1:]))


def test_dropped_signal_is_null_never_zero():
    src, clock = make()
    src.dropped_signals = {"motor_temp"}
    run(src, clock, 5)
    assert all(s.values["motor_temp"] is None for s in src.samples()[-5:])
    assert all(s.values["vibration_rms"] is not None for s in src.samples()[-5:])


def test_stop_returns_to_normal_values():
    src, clock = make("S2", onset=0, ramp=10)
    run(src, clock, 40)
    assert tail_mean(src, "motor_temp", 10) > 70
    src.send(build_command("stop"))
    run(src, clock, 15)
    assert tail_mean(src, "motor_temp", 10) == pytest.approx(55.0, abs=1.0)


def test_parse_message_from_the_sheet_and_nulls():
    raw = (MOCKS / "telemetry_sample.json").read_text(encoding="utf-8")
    sample = parse_telemetry_message(raw)
    assert sample.seq == 1842 and sample.values["motor_temp"] == 62.4
    assert sample.timestamp == datetime(2026, 11, 9, 10, 32, 5, tzinfo=timezone.utc)
    data = json.loads(raw)
    data["motor_temp"] = None
    del data["throughput"]
    sample = parse_telemetry_message(json.dumps(data))
    assert sample.values["motor_temp"] is None and sample.values["throughput"] is None


def test_mqtt_ingest_dedupes_and_counts_losses():
    src = MqttTelemetrySource("localhost", 1883, "t", "c")
    base = parse_telemetry_message((MOCKS / "telemetry_sample.json").read_text(encoding="utf-8"))
    from dataclasses import replace
    assert src.ingest(replace(base, seq=1))
    assert not src.ingest(replace(base, seq=1))      # doublon QoS 1
    assert src.ingest(replace(base, seq=4))          # 2 et 3 perdus
    assert src.stats == {"received": 2, "duplicates": 1, "lost": 2, "invalid": 0}


def test_mqtt_send_refuses_when_disconnected():
    src = MqttTelemetrySource("localhost", 1883, "t", "c")
    result = src.send(build_command("reset"))
    assert not result.ok


def test_build_command_matches_the_sheet():
    assert build_command("start", "S1", 30, 180, 42) == {
        "command": "start", "scenario_id": "S1", "onset_delay_s": 30, "ramp_s": 180, "seed": 42}
    assert build_command("stop") == {"command": "stop"}
    assert build_command("reset") == {"command": "reset"}
    with pytest.raises(ValueError):
        build_command("start", "S9")
    with pytest.raises(ValueError):
        build_command("start", "S1", ramp_s=0)
    with pytest.raises(ValueError):
        build_command("explode")


def test_parse_bloc_a_telemetry_message():
    raw = json.dumps({
        "ts": "2026-12-17T21:30:10+00:00",
        "sim_time_s": 130.0,
        "motor_temp_c": 40.12,
        "vibration_mm_s": 1.177,
        "motor_current_a": 2.01,
        "belt_speed_m_s": 0.5,
        "throughput_bpm": 119.8,
    })
    sample = parse_telemetry_message(raw)
    assert sample.seq == 130
    assert sample.values["motor_temp"] == 40.12
    assert sample.values["vibration_rms"] == 1.177
    assert sample.values["motor_current"] == 2.01
    assert sample.values["belt_speed"] == 0.5
    assert sample.values["throughput"] == 119.8


def test_bloc_a_commands_and_event_status():
    assert build_bloc_a_command("start", "misalignment", 300) == {"fault": "misalignment", "ramp_s": 300}
    assert build_bloc_a_command("start", "none", 300) == {"fault": "none"}
    assert build_bloc_a_command("stop") == {"fault": "none"}
    assert build_bloc_a_command("reset") == {"fault": "none"}

    src = MqttTelemetrySource(
        "localhost", 1883, "factory/line1/conveyor1/telemetry",
        "factory/line1/control/fault", topic_events="factory/line1/events/fault",
        profile="bloc_a",
    )
    src.ingest_event(json.dumps({"event": "fault_change", "fault": "misalignment", "sim_time_s": 100.0, "ramp_s": 200.0}))
    raw = json.dumps({
        "ts": "2026-12-17T21:31:50+00:00", "sim_time_s": 200.0,
        "motor_temp_c": 46.0, "vibration_mm_s": 3.2, "motor_current_a": 2.4,
        "belt_speed_m_s": 0.5, "throughput_bpm": 112.0,
    })
    src.ingest(parse_telemetry_message(raw))
    st = src.status()
    assert st["scenario_id"] == "misalignment"
    assert st["running"] is True
    assert st["phase"] == "dérive en cours"
    assert st["progress"] == pytest.approx(0.5)
