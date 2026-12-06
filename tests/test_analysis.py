"""
Unit tests for analyze() in src/testing/analysis.py.

Run:  pytest tests/test_analysis.py -v
"""
from datetime import datetime

import pytest

from src.testing.analysis import analyze
from src.testing.sampling import SampleAttempt, SamplingResult, COUNT_LIMIT
from src.testing.test_framework import Measurement


def make_result(readings):
    """A SamplingResult from a list of readings; None means a failed reading."""
    attempts = []
    for slot, value in enumerate(readings):
        if value is None:
            measurement, error = None, "failed"
        else:
            measurement, error = Measurement("greenlee", value, datetime.now().astimezone()), None
        attempts.append(SampleAttempt(slot, slot * 0.5, slot * 0.5, 0.1, measurement, error))
    return SamplingResult("greenlee", tuple(attempts), 0, 1.0, COUNT_LIMIT)


def test_normal_values():
    stats = analyze(make_result([1.0, 2.0, 3.0, 4.0]))

    assert stats["mean"] == 2.5
    assert stats["median"] == 2.5
    assert stats["std_dev"] == pytest.approx(1.2909944)
    assert stats["min"] == 1.0
    assert stats["max"] == 4.0


def test_failed_readings_are_ignored():
    stats = analyze(make_result([1.0, None, 3.0, None]))

    assert stats["mean"] == 2.0
    assert stats["min"] == 1.0
    assert stats["max"] == 3.0


def test_no_successful_readings_gives_none():
    stats = analyze(make_result([None, None]))

    assert stats == {"mean": None, "median": None, "std_dev": None, "min": None, "max": None}


def test_one_reading_has_no_std_dev():
    stats = analyze(make_result([2.5]))

    assert stats == {"mean": 2.5, "median": 2.5, "std_dev": None, "min": 2.5, "max": 2.5}


def test_zero_and_negative_values_are_included():
    stats = analyze(make_result([-2.0, 0.0, 2.0]))

    assert stats["mean"] == 0.0
    assert stats["median"] == 0.0
    assert stats["std_dev"] == 2.0
    assert stats["min"] == -2.0
    assert stats["max"] == 2.0
