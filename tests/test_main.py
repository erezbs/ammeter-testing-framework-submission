"""
Unit tests for the exit code and the final summary of main.py.

main() runs in-process with prepared results instead of real test runs,
so no emulator is started and nothing waits.

Run:  pytest tests/test_main.py -v
"""
from datetime import datetime

import pytest

import main
from src.testing.results import list_runs, load_run
from src.testing.sampling import SampleAttempt, SamplingResult, COUNT_LIMIT, DURATION_LIMIT
from src.testing.test_framework import Measurement

TEST_CONFIG = """\
testing:
  sampling:
    measurements_count: 2
    total_duration_seconds: 1
    sampling_frequency_hz: 2
  timeout_seconds: 1
ammeters:
  greenlee:
    port: 6001
    command: "TEST_GREENLEE"
  entes:
    port: 6002
    command: "TEST_ENTES"
  circutor:
    port: 6003
    command: "TEST_CIRCUTOR"
result_management:
  results_dir: "{results_dir}"
"""


def make_result(ammeter, readings, missed=0, stop_reason=COUNT_LIMIT):
    """A SamplingResult from a list of readings; None means a failed reading."""
    attempts = []
    for slot, value in enumerate(readings):
        if value is None:
            measurement, error = None, "Ammeter timed out"
        else:
            measurement, error = Measurement(ammeter, value, datetime.now().astimezone()), None
        attempts.append(SampleAttempt(slot, slot * 0.5, slot * 0.5, 0.1, measurement, error))
    return SamplingResult(ammeter, tuple(attempts), missed, 1.0, stop_reason)


@pytest.fixture
def config_path(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(TEST_CONFIG.format(results_dir=(tmp_path / "results").as_posix()),
                    encoding="utf-8")
    return path


@pytest.fixture
def fake_runs(monkeypatch):
    """Replace real test runs: readings[name] is the list of readings for that ammeter
    (or a ready SamplingResult). Returns the list of ammeters that were tested, in order."""
    readings = {"greenlee": [1.0, 2.0], "entes": [3.0, 4.0], "circutor": [5.0, 6.0]}
    tested = []

    def fake_run_test(framework, name):
        tested.append(name)
        prepared = readings[name]
        return prepared if isinstance(prepared, SamplingResult) else make_result(name, prepared)

    monkeypatch.setattr(main, "start_emulators", lambda framework, names: None)
    monkeypatch.setattr(main.AmmeterTestFramework, "run_test", fake_run_test)
    return readings, tested


def saved_ammeters(config_path):
    config = main.AmmeterTestFramework(config_path).config
    return sorted(run["ammeter"] for run in list_runs(config))


def test_all_ok_returns_0(config_path, fake_runs):
    assert main.main(["--config", str(config_path)]) == 0
    assert saved_ammeters(config_path) == ["circutor", "entes", "greenlee"]


def test_some_failed_readings_still_return_0(config_path, fake_runs):
    readings, _ = fake_runs
    readings["entes"] = [None, 4.0]          # 1 of 2 readings failed

    assert main.main(["--config", str(config_path)]) == 0
    assert saved_ammeters(config_path) == ["circutor", "entes", "greenlee"]


def test_no_successful_reading_returns_1_and_testing_continues(config_path, fake_runs, capsys):
    readings, tested = fake_runs
    readings["entes"] = [None, None]         # every reading failed

    assert main.main(["--config", str(config_path)]) == 1
    assert tested == ["greenlee", "entes", "circutor"]        # the others were still tested
    assert saved_ammeters(config_path) == ["circutor", "entes", "greenlee"]
    assert "entes: no successful readings" in capsys.readouterr().out

    # The failed run is saved with its errors.
    config = main.AmmeterTestFramework(config_path).config
    entes = [r for r in list_runs(config) if r["ammeter"] == "entes"][0]
    saved = load_run(entes["run_id"], config)
    assert [a["error"] for a in saved["attempts"]] == ["Ammeter timed out", "Ammeter timed out"]


def test_save_failure_returns_1_and_testing_continues(config_path, fake_runs, monkeypatch, capsys):
    _, tested = fake_runs
    real_save_run = main.save_run

    def save_run_failing_for_greenlee(result, config):
        if result.ammeter == "greenlee":
            raise OSError("Could not save run: No space left on device")
        return real_save_run(result, config)

    monkeypatch.setattr(main, "save_run", save_run_failing_for_greenlee)

    assert main.main(["--config", str(config_path)]) == 1
    assert tested == ["greenlee", "entes", "circutor"]
    assert saved_ammeters(config_path) == ["circutor", "entes"]   # the others were saved
    assert "greenlee: could not save the run" in capsys.readouterr().out


# ---------- final summary ----------

def summary_row(output, name):
    """The words of the ammeter's row in the first summary table, or None."""
    for line in output.splitlines():
        if line.split()[:1] == [name]:
            return line.split()
    return None


@pytest.mark.parametrize("result, saved, expected", [
    (make_result("entes", [1.0, 2.0]), True, "COMPLETE"),
    (make_result("entes", [1.0, 2.0], stop_reason=DURATION_LIMIT), True, "COMPLETE"),
    (make_result("entes", [None, 2.0]), True, "PARTIAL"),
    (make_result("entes", [1.0, 2.0], missed=1), True, "PARTIAL"),
    (make_result("entes", [None, None]), True, "FAILED"),
    (make_result("entes", []), True, "FAILED"),
    (make_result("entes", [1.0, 2.0]), False, "FAILED"),
], ids=["all_ok", "duration_limit_is_not_partial", "failed_reading", "missed_slot",
        "no_successful_reading", "no_attempt", "not_saved"])
def test_status(result, saved, expected):
    assert main.status(result, saved) == expected


def test_summary_for_several_ammeters(config_path, fake_runs, capsys):
    readings, _ = fake_runs
    # The test plan has 2 slots (1 s at 2 Hz): attempts + missed slots never exceed 2.
    readings["entes"] = make_result("entes", [4.0], missed=1, stop_reason=DURATION_LIMIT)
    readings["circutor"] = [None, None]

    assert main.main(["--config", str(config_path)]) == 1
    out = capsys.readouterr().out

    assert out.count("Test summary") == 1                    # one summary, at the end
    assert summary_row(out, "greenlee")[1] == "COMPLETE"
    assert summary_row(out, "entes")[1] == "PARTIAL"
    assert summary_row(out, "circutor")[1] == "FAILED"
    assert "entes: 1 sampling slot(s) missed" in out
    assert "circutor: no successful readings" in out
    # Identical errors are grouped with a count, the original message is kept.
    assert "circutor: 2 x Ammeter timed out" in out
    assert "1 complete, 1 partial, 1 failed -> exit code 1" in out


def test_summary_for_one_ammeter(config_path, fake_runs, capsys):
    _, tested = fake_runs

    assert main.main(["--config", str(config_path), "--ammeter", "entes"]) == 0
    out = capsys.readouterr().out

    assert tested == ["entes"]
    assert summary_row(out, "entes")[1] == "COMPLETE"
    assert summary_row(out, "greenlee") is None
    assert "Problems\nnone" in out
    assert "1 complete, 0 partial, 0 failed -> exit code 0" in out


def test_summary_keeps_the_save_error_details(config_path, fake_runs, monkeypatch, capsys):
    def save_run_failing(result, config):
        raise OSError("Could not save run: No space left on device")

    monkeypatch.setattr(main, "save_run", save_run_failing)

    assert main.main(["--config", str(config_path), "--ammeter", "greenlee"]) == 1
    out = capsys.readouterr().out

    assert summary_row(out, "greenlee")[1] == "FAILED"
    assert ("greenlee: could not save the run - Could not save run: No space left on device"
            in out)
    assert "(not saved)" in out
