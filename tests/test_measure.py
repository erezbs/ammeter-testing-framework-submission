"""
Unit tests for AmmeterTestFramework.measure() and its optional timeout override.

The real client is replaced by a fake that records what it was called with,
so no emulator or network is needed. A temporary test config is used, so the
tests don't depend on the real config/config.yaml.

Run:  pytest tests/test_measure.py -v
"""
import math
from datetime import datetime

import pytest

import src.testing.test_framework as tf
from Ammeters.client import AmmeterError
from src.testing.test_framework import AmmeterTestFramework, Measurement

TEST_CONFIG = """\
testing:
  sampling:
    measurements_count: 10
    total_duration_seconds: 5
    sampling_frequency_hz: 2
  timeout_seconds: 4
ammeters:
  greenlee:
    port: 6001
    command: "TEST_GREENLEE"
  entes:
    port: 6002
    command: "TEST_ENTES"
result_management:
  results_dir: "results"
"""


@pytest.fixture
def framework(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(TEST_CONFIG, encoding="utf-8")
    return AmmeterTestFramework(config_path)   # test config: timeout 4 s


@pytest.fixture
def calls(monkeypatch):
    """Replace the client: record every call and return 1.5 A."""
    recorded = []

    def fake_request(port, command, timeout):
        recorded.append({"port": port, "command": command, "timeout": timeout})
        return 1.5

    monkeypatch.setattr(tf, "request_current_from_ammeter", fake_request)
    return recorded


def test_default_uses_configured_timeout(framework, calls):
    framework.measure("greenlee")

    assert calls == [{"port": 6001, "command": b"TEST_GREENLEE", "timeout": 4}]


def test_smaller_override_is_used(framework, calls):
    framework.measure("greenlee", timeout=0.5)
    assert calls[0]["timeout"] == 0.5


def test_larger_override_is_capped_at_configured_timeout(framework, calls):
    framework.measure("greenlee", timeout=60)
    assert calls[0]["timeout"] == framework.timeout


@pytest.mark.parametrize("bad_timeout", [0, -1, math.inf, math.nan, True, "1"],
                         ids=["zero", "negative", "inf", "nan", "bool", "text"])
def test_invalid_override_is_rejected(framework, calls, bad_timeout):
    with pytest.raises(ValueError, match="timeout must be a positive, finite number"):
        framework.measure("greenlee", timeout=bad_timeout)
    assert calls == []


def test_measure_still_returns_a_measurement(framework, calls):
    # Backward compatibility: same call, same result shape as before.
    m = framework.measure("entes")

    assert isinstance(m, Measurement)
    assert m.ammeter == "entes"
    assert m.current_amps == 1.5
    assert isinstance(m.timestamp, datetime) and m.timestamp.tzinfo is not None


def test_unknown_ammeter_is_still_rejected(framework, calls):
    with pytest.raises(ValueError, match="Unknown ammeter 'fluke'"):
        framework.measure("fluke", timeout=0.5)
    assert calls == []


def test_ammeter_error_still_reaches_the_caller(framework, monkeypatch):
    def failing_request(port, command, timeout):
        raise AmmeterError("Ammeter on port 5001 timed out")

    monkeypatch.setattr(tf, "request_current_from_ammeter", failing_request)
    with pytest.raises(AmmeterError, match="timed out"):
        framework.measure("greenlee", timeout=0.5)
