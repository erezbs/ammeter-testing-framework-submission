"""
Unit tests for the console reporting helpers (src/testing/reporting.py).

The printed summary itself is tested through main() in tests/test_main.py.

Run:  pytest tests/test_reporting.py -v
"""
from datetime import datetime

import pytest

from src.testing import reporting
from src.testing.sampling import SampleAttempt, SamplingResult, COUNT_LIMIT
from src.testing.test_framework import Measurement


def test_timing_covers_failed_attempts_too():
    ok = Measurement("entes", 1.0, datetime.now().astimezone())
    result = SamplingResult("entes", (
        SampleAttempt(0, 0.0, 0.0, 0.1, ok, None),
        SampleAttempt(1, 0.5, 0.8, 0.7, None, "Ammeter timed out"),   # failed, slow and late
    ), 0, 1.5, COUNT_LIMIT)

    avg_latency, max_latency, max_delay = reporting.timing(result)

    assert avg_latency == pytest.approx(0.4)
    assert max_latency == pytest.approx(0.7)
    assert max_delay == pytest.approx(0.3)


def test_timing_is_na_without_attempts():
    no_attempts = SamplingResult("entes", (), 0, 0.0, COUNT_LIMIT)

    assert reporting.timing(no_attempts) == (None, None, None)
    assert reporting.ms(None) == "n/a"
