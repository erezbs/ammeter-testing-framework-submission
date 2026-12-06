"""
Unit tests for the sampling engine (src/testing/sampling.py) and run_test().

A FakeClock replaces time.monotonic() / time.sleep(), and a FakeMeasure
"takes" a chosen number of seconds per reading, so nothing really waits.

Run:  pytest tests/test_sampling.py -v
"""
from datetime import datetime

import pytest

import src.testing.test_framework as tf
from Ammeters.client import AmmeterError
from src.testing.sampling import run_sampling, COUNT_LIMIT, DURATION_LIMIT
from src.testing.test_framework import AmmeterTestFramework, Measurement

FAIL = "fail"   # in a FakeMeasure script: this reading raises AmmeterError


class FakeClock:
    """monotonic() and sleep(). Every sleep oversleeps by `jitter` seconds;
    `once` adds extra oversleep to the first sleeps, one value per sleep."""

    def __init__(self, jitter: float = 0.0, start: float = 100.0, once=()):
        self.now = start
        self.jitter = jitter
        self.once = list(once)

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        extra = self.once.pop(0) if self.once else 0.0
        self.now += seconds + self.jitter + extra


class FakeMeasure:
    """measure(timeout): each call takes the next latency from the script (or FAIL)."""

    def __init__(self, clock, script, default_latency=0.1):
        self.clock = clock
        self.script = list(script)
        self.default_latency = default_latency
        self.timeouts = []      # the timeout given to every call

    def __call__(self, timeout: float) -> Measurement:
        self.timeouts.append(timeout)
        step = self.script.pop(0) if self.script else self.default_latency
        if step == FAIL:
            self.clock.now += 0.1
            raise AmmeterError(f"reading {len(self.timeouts)} failed")
        self.clock.now += step
        return Measurement("greenlee", float(len(self.timeouts)), datetime.now().astimezone())


def sample(clock, measure, count=5, duration_s=10, frequency_hz=2, timeout_s=5):
    return run_sampling("greenlee", measure, count=count, duration_s=duration_s,
                        frequency_hz=frequency_hz, timeout_s=timeout_s,
                        clock=clock.monotonic, sleep=clock.sleep)


def starts(result):
    return [a.started_s for a in result.attempts]


# ---------- the reference scenario from the task ----------

def test_reference_scenario():
    clock = FakeClock()
    result = sample(clock, FakeMeasure(clock, [0.1, 0.2, 0.8, 0.1, 0.1]))

    assert starts(result) == pytest.approx([0, 0.5, 1, 2, 2.5])
    assert result.missed_slots == 1
    assert result.duration_s == pytest.approx(2.6)
    assert result.stop_reason == COUNT_LIMIT
    assert (result.attempted, result.successful, result.failed) == (5, 5, 0)


# ---------- limits ----------

def test_stops_at_count_limit():
    clock = FakeClock()
    result = sample(clock, FakeMeasure(clock, []), count=3)

    assert result.attempted == 3
    assert result.stop_reason == COUNT_LIMIT


def test_stops_at_duration_limit():
    clock = FakeClock()
    result = sample(clock, FakeMeasure(clock, []), count=100, duration_s=2)

    assert starts(result) == pytest.approx([0, 0.5, 1, 1.5])   # no slot at 2.0
    assert result.stop_reason == DURATION_LIMIT


def test_never_starts_at_or_after_the_deadline():
    # The sleep to the 0.5 s slot oversleeps to 1.1 s - past the 1 s deadline.
    clock = FakeClock(jitter=0.6)
    result = sample(clock, FakeMeasure(clock, []), count=10, duration_s=1)

    assert starts(result) == pytest.approx([0])
    assert result.stop_reason == DURATION_LIMIT


def test_float_rounding_does_not_add_a_reading_at_the_deadline():
    # 49 * (1 / 49) = 0.9999999999999999 in floating point - still not inside a 1 s test.
    clock = FakeClock(start=0.0)
    result = sample(clock, FakeMeasure(clock, [], default_latency=0.0),
                    count=100, duration_s=1, frequency_hz=49)

    assert result.attempted == 49
    assert result.stop_reason == DURATION_LIMIT


# ---------- waking up late ----------

def test_oversleeping_a_whole_slot_uses_the_latest_slot():
    # The sleep to the 0.5 s slot wakes at 1.6 s: slots 0.5 and 1.0 have passed,
    # so the reading belongs to the 1.5 s slot (0.1 s late), not to 0.5 s.
    clock = FakeClock(once=[1.1])
    result = sample(clock, FakeMeasure(clock, []), count=3)

    assert [a.slot for a in result.attempts] == [0, 3, 4]
    assert [a.scheduled_s for a in result.attempts] == pytest.approx([0, 1.5, 2.0])
    assert result.attempts[1].timing_error_s == pytest.approx(0.1)
    assert result.missed_slots == 2


def test_waking_after_the_deadline_counts_the_missed_slots():
    # 2 s test at 2 Hz: slots 0, 0.5, 1, 1.5. After the first reading the sleep
    # wakes at 2.3 s - slots 0.5, 1 and 1.5 were missed, and no new reading starts.
    clock = FakeClock(once=[1.9])
    result = sample(clock, FakeMeasure(clock, []), count=10, duration_s=2)

    assert result.attempted == 1
    assert result.missed_slots == 3
    assert result.stop_reason == DURATION_LIMIT


# ---------- success and failure ----------

def test_failures_are_recorded_and_sampling_continues():
    clock = FakeClock()
    result = sample(clock, FakeMeasure(clock, [0.1, FAIL, 0.1, FAIL, 0.1]))

    assert (result.attempted, result.successful, result.failed) == (5, 3, 2)
    assert result.errors == ["reading 2 failed", "reading 4 failed"]
    assert [m.current_amps for m in result.measurements] == [1.0, 3.0, 5.0]
    failed = result.attempts[1]                  # reading, error and timing stay together
    assert failed.measurement is None and failed.error == "reading 2 failed"
    assert failed.started_s == pytest.approx(0.5)


def test_all_failures_give_no_measurements():
    clock = FakeClock()
    result = sample(clock, FakeMeasure(clock, [FAIL] * 5))

    assert (result.attempted, result.successful, result.failed) == (5, 0, 5)
    assert result.measurements == []
    assert result.stop_reason == COUNT_LIMIT


def test_unexpected_errors_are_not_caught():
    clock = FakeClock()

    def broken_measure(timeout):
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError, match="bug"):
        sample(clock, broken_measure)


# ---------- timing ----------

def test_slow_reading_skips_the_slots_it_ran_over():
    clock = FakeClock()
    result = sample(clock, FakeMeasure(clock, [1.3, 0.1]), count=2)

    # The first reading runs 0 -> 1.3 s, over the 0.5 and 1.0 slots: next start 1.5 s.
    assert starts(result) == pytest.approx([0, 1.5])
    assert result.missed_slots == 2


def test_sleep_jitter_does_not_skip_slots():
    clock = FakeClock(jitter=0.03)   # every sleep wakes 30 ms late
    result = sample(clock, FakeMeasure(clock, []))

    assert result.missed_slots == 0
    assert [a.timing_error_s for a in result.attempts[1:]] == pytest.approx([0.03] * 4)


def test_no_cumulative_drift():
    # 50 slots at 10 Hz, every sleep 10 ms late: the last start is still ~10 ms late,
    # not 50 x 10 ms, because every slot time is counted from the start.
    clock = FakeClock(jitter=0.01)
    result = sample(clock, FakeMeasure(clock, [], default_latency=0.05),
                    count=50, duration_s=10, frequency_hz=10)

    assert result.attempted == 50
    assert result.attempts[-1].scheduled_s == pytest.approx(4.9)
    assert result.attempts[-1].timing_error_s == pytest.approx(0.01)


def test_each_reading_gets_only_the_time_left():
    clock = FakeClock()
    measure = FakeMeasure(clock, [])
    sample(clock, measure, count=10, duration_s=2, timeout_s=5)

    # Starts at 0, 0.5, 1, 1.5 s with a 2 s test: time left 2, 1.5, 1, 0.5 (all < 5 s).
    assert measure.timeouts == pytest.approx([2, 1.5, 1, 0.5])


def test_timeout_never_exceeds_the_configured_timeout():
    clock = FakeClock()
    measure = FakeMeasure(clock, [])
    sample(clock, measure, count=2, duration_s=10, timeout_s=0.3)

    assert measure.timeouts == pytest.approx([0.3, 0.3])


# ---------- run_test() in the framework ----------

TEST_CONFIG = """\
testing:
  sampling:
    measurements_count: 7
    total_duration_seconds: 3
    sampling_frequency_hz: 4
  timeout_seconds: 2
ammeters:
  greenlee:
    port: 6001
    command: "TEST_GREENLEE"
result_management:
  results_dir: "results"
"""


@pytest.fixture
def framework(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(TEST_CONFIG, encoding="utf-8")
    return AmmeterTestFramework(path)


def test_run_test_uses_the_config(framework, monkeypatch):
    calls = []
    monkeypatch.setattr(tf, "run_sampling", lambda name, **kwargs: calls.append((name, kwargs)))

    framework.run_test("greenlee")

    name, kwargs = calls[0]
    assert name == "greenlee"
    assert (kwargs["count"], kwargs["duration_s"], kwargs["frequency_hz"], kwargs["timeout_s"]) \
        == (7, 3, 4, 2)


def test_run_test_passes_the_timeout_to_measure(framework, monkeypatch):
    seen = []
    monkeypatch.setattr(framework, "measure",
                        lambda name, timeout=None: seen.append((name, timeout)))
    monkeypatch.setattr(tf, "run_sampling", lambda name, measure, **kwargs: measure(0.25))

    framework.run_test("greenlee")

    assert seen == [("greenlee", 0.25)]


def test_run_test_rejects_unknown_ammeter_before_sampling(framework, monkeypatch):
    calls = []
    monkeypatch.setattr(tf, "run_sampling", lambda *args, **kwargs: calls.append(args))

    with pytest.raises(ValueError, match="Unknown ammeter 'fluke'"):
        framework.run_test("fluke")
    assert calls == []
