"""
Unit tests for result management (src/testing/results.py).
Every test saves into its own temporary folder.

Run:  pytest tests/test_results.py -v
"""
import errno
import json
import uuid
from datetime import datetime

import pytest

import src.testing.results as results
from src.testing.results import save_run, load_run, list_runs, compare_runs
from src.testing.sampling import SampleAttempt, SamplingResult, COUNT_LIMIT
from src.testing.test_framework import Measurement


@pytest.fixture
def config(tmp_path):
    return {
        "testing": {
            "sampling": {"measurements_count": 3, "total_duration_seconds": 2,
                         "sampling_frequency_hz": 2},
            "timeout_seconds": 1,
        },
        "ammeters": {
            "greenlee": {"port": 6001, "command": "TEST_GREENLEE"},
            "entes": {"port": 6002, "command": "TEST_ENTES"},
        },
        "result_management": {"results_dir": str(tmp_path / "results")},
    }


def make_result(readings, ammeter="greenlee"):
    """A SamplingResult from a list of readings; None means a failed reading."""
    attempts = []
    for slot, value in enumerate(readings):
        if value is None:
            measurement, error = None, "Ammeter on port 6001 timed out"
        else:
            measurement = Measurement(ammeter, value, datetime(2026, 12, 4, 10, 0, slot).astimezone())
            error = None
        attempts.append(SampleAttempt(slot, slot * 0.5, slot * 0.5 + 0.01, 0.1, measurement, error))
    return SamplingResult(ammeter, tuple(attempts), 1, 1.6, COUNT_LIMIT)


def saved_files(config):
    return sorted(results._results_dir(config).glob("*.json"))


# ---------- save ----------

def test_save_creates_one_file_named_by_the_run_id(config):
    run_id = save_run(make_result([1.0, 2.0]), config)

    assert str(uuid.UUID(run_id)) == run_id            # a real UUID
    assert [p.name for p in saved_files(config)] == [f"{run_id}.json"]


def test_each_save_gets_a_new_id(config):
    first = save_run(make_result([1.0]), config)
    second = save_run(make_result([2.0]), config)

    assert first != second
    assert len(saved_files(config)) == 2


def test_saved_file_contains_everything(config):
    run_id = save_run(make_result([1.0, None, 3.0]), config)
    run = json.loads(saved_files(config)[0].read_text(encoding="utf-8"))

    assert run["run_id"] == run_id
    assert datetime.fromisoformat(run["timestamp"]).tzinfo is not None
    assert run["ammeter"] == "greenlee"
    assert run["config"] == {
        "sampling": {"measurements_count": 3, "total_duration_seconds": 2,
                     "sampling_frequency_hz": 2},
        "timeout_seconds": 1,
        "ammeter": {"port": 6001, "command": "TEST_GREENLEE"},
    }
    assert (run["attempted"], run["successful"], run["failed"], run["missed_slots"]) == (3, 2, 1, 1)
    assert (run["stop_reason"], run["duration_s"]) == ("count_limit", 1.6)

    ok, failed = run["attempts"][0], run["attempts"][1]
    assert ok["current_amps"] == 1.0 and ok["error"] is None
    assert datetime.fromisoformat(ok["measured_at"]).second == 0
    assert (ok["slot"], ok["scheduled_s"], ok["started_s"], ok["latency_s"]) == (0, 0.0, 0.01, 0.1)
    assert ok["timing_error_s"] == pytest.approx(0.01)
    assert failed["current_amps"] is None and failed["measured_at"] is None
    assert failed["error"] == "Ammeter on port 6001 timed out"

    assert run["statistics"]["mean"] == 2.0 and run["statistics"]["max"] == 3.0


def test_save_never_overwrites_an_existing_file(config, monkeypatch):
    fixed_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(results.uuid, "uuid4", lambda: fixed_id)
    save_run(make_result([1.0]), config)
    original = saved_files(config)[0].read_text(encoding="utf-8")

    with pytest.raises(FileExistsError, match="already exists"):
        save_run(make_result([99.0]), config)        # same ID again

    assert saved_files(config)[0].read_text(encoding="utf-8") == original


def test_failed_write_leaves_no_half_written_file(config, monkeypatch):
    # Simulate a full disk: part of the text is written, then the write fails.
    kept_id = save_run(make_result([1.0]), config)
    kept_text = saved_files(config)[0].read_text(encoding="utf-8")
    real_open = open

    class FullDiskFile:
        def __init__(self, path):
            self.file = real_open(path, "x", encoding="utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.file.close()
            return False

        def write(self, text):
            self.file.write(text[:20])
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(results, "open", lambda path, mode, encoding: FullDiskFile(path),
                        raising=False)

    with pytest.raises(OSError, match="Could not save run .* No space left on device"):
        save_run(make_result([2.0]), config)

    assert [p.name for p in saved_files(config)] == [f"{kept_id}.json"]   # no partial file
    assert saved_files(config)[0].read_text(encoding="utf-8") == kept_text  # old file untouched


def test_failed_open_never_deletes_an_existing_file(config, monkeypatch):
    # A file with this run ID already exists, and opening fails (not "already exists"):
    # the existing file must stay as it is.
    fixed_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(results.uuid, "uuid4", lambda: fixed_id)
    save_run(make_result([1.0]), config)
    original = saved_files(config)[0].read_text(encoding="utf-8")

    def denied_open(*args, **kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(results, "open", denied_open, raising=False)

    with pytest.raises(OSError, match="Could not save run .* Permission denied"):
        save_run(make_result([2.0]), config)

    assert saved_files(config)[0].read_text(encoding="utf-8") == original


# ---------- load ----------

def test_load_returns_the_saved_run(config):
    run_id = save_run(make_result([1.0, 2.0]), config)
    on_disk = json.loads(saved_files(config)[0].read_text(encoding="utf-8"))

    assert load_run(run_id, config) == on_disk


def test_missing_statistics_are_saved_and_loaded_as_none(config):
    run_id = save_run(make_result([None, None]), config)

    assert load_run(run_id, config)["statistics"] == {
        "mean": None, "median": None, "std_dev": None, "min": None, "max": None}


def test_load_unknown_run_id(config):
    with pytest.raises(FileNotFoundError, match="No saved run with ID"):
        load_run(str(uuid.uuid4()), config)


@pytest.mark.parametrize("bad_id", ["../secret", "abc", "", None, 123],
                         ids=["path", "text", "empty", "none", "number"])
def test_load_invalid_run_id(config, bad_id):
    with pytest.raises(ValueError, match="Invalid run ID"):
        load_run(bad_id, config)


@pytest.mark.parametrize("content", [b"", b"{not json", b"[1, 2]", b'{"run_id": "x"}', b"\xff\xfe"],
                         ids=["empty", "broken_json", "not_a_dict", "missing_data", "not_utf8"])
def test_invalid_result_file(config, content):
    run_id = str(uuid.uuid4())
    folder = results._results_dir(config)
    folder.mkdir(parents=True)
    (folder / f"{run_id}.json").write_bytes(content)

    with pytest.raises(ValueError, match="is not a valid result"):
        load_run(run_id, config)


VALID_STATISTICS = {"mean": 2.0, "median": 2, "std_dev": None, "min": 1.5, "max": 3}


def write_run_file(config, statistics):
    """Write a result file with the given statistics and return its run ID."""
    run_id = str(uuid.uuid4())
    run = {"run_id": run_id, "timestamp": "2026-12-04T10:00:00+00:00",
           "ammeter": "greenlee", "statistics": statistics}
    folder = results._results_dir(config)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{run_id}.json").write_text(json.dumps(run), encoding="utf-8")
    return run_id


def test_statistics_with_numbers_and_none_are_accepted(config):
    run_id = write_run_file(config, VALID_STATISTICS)
    assert load_run(run_id, config)["statistics"] == VALID_STATISTICS


@pytest.mark.parametrize("bad_statistics", [
    {k: v for k, v in VALID_STATISTICS.items() if k != "mean"},
    {**VALID_STATISTICS, "mean": "2.0"},
    {**VALID_STATISTICS, "max": True},
    {**VALID_STATISTICS, "min": [1.5]},
], ids=["missing_metric", "text", "bool", "list"])
def test_invalid_statistics_are_rejected(config, bad_statistics):
    run_id = write_run_file(config, bad_statistics)

    with pytest.raises(ValueError, match="is not a valid result: invalid statistics"):
        load_run(run_id, config)


# ---------- list ----------

def test_list_all_runs_oldest_first(config):
    first = save_run(make_result([1.0]), config)
    second = save_run(make_result([2.0], ammeter="entes"), config)
    # Make the first run the newest, to prove the list is sorted by time.
    path = results._results_dir(config) / f"{first}.json"
    run = json.loads(path.read_text(encoding="utf-8"))
    run["timestamp"] = "2099-01-01T00:00:00+00:00"
    path.write_text(json.dumps(run), encoding="utf-8")

    assert [s["run_id"] for s in list_runs(config)] == [second, first]


def test_list_filtered_by_ammeter(config):
    greenlee = save_run(make_result([1.0]), config)
    save_run(make_result([2.0], ammeter="entes"), config)

    summaries = list_runs(config, ammeter="greenlee")
    assert [s["run_id"] for s in summaries] == [greenlee]
    assert summaries[0]["ammeter"] == "greenlee"


def test_list_with_no_results_folder(config):
    assert list_runs(config) == []


def test_list_skips_invalid_files_with_a_warning(config, monkeypatch):
    warnings = []
    monkeypatch.setattr(results.logger, "warning", warnings.append)
    good = save_run(make_result([1.0]), config)
    (results._results_dir(config) / "broken.json").write_text("{not json", encoding="utf-8")

    assert [s["run_id"] for s in list_runs(config)] == [good]
    assert len(warnings) == 1 and "broken.json" in warnings[0]


def edit_saved_run(config, run_id, change):
    """Change one saved run file in place: change(run) edits the loaded dictionary."""
    path = results._results_dir(config) / f"{run_id}.json"
    run = json.loads(path.read_text(encoding="utf-8"))
    change(run)
    path.write_text(json.dumps(run), encoding="utf-8")


@pytest.mark.parametrize("change", [
    lambda run: run.pop("stop_reason"),
    lambda run: run.update(stop_reason=None),
    lambda run: run.update(stop_reason=" "),
    lambda run: run.pop("successful"),
    lambda run: run.update(successful=True),
    lambda run: run.update(successful="20"),
    lambda run: run.update(successful=-1),
    lambda run: run.update(timestamp=123),
    lambda run: run.update(ammeter=None),
    lambda run: run.update(ammeter=""),
    lambda run: run.update(run_id=str(uuid.uuid4())),
], ids=["no_stop_reason", "null_stop_reason", "blank_stop_reason", "no_successful",
        "bool_successful", "text_successful", "negative_successful", "number_timestamp",
        "null_ammeter", "empty_ammeter", "run_id_not_file_name"])
def test_list_skips_runs_with_invalid_fields(config, monkeypatch, change):
    # Several of these used to make --list crash with a TypeError.
    warnings = []
    monkeypatch.setattr(results.logger, "warning", warnings.append)
    good = save_run(make_result([1.0]), config)
    bad = save_run(make_result([2.0]), config)
    edit_saved_run(config, bad, change)

    assert [s["run_id"] for s in list_runs(config)] == [good]
    assert len(warnings) == 1 and bad in warnings[0]


def test_a_folder_instead_of_a_result_file_is_rejected(config, monkeypatch):
    warnings = []
    monkeypatch.setattr(results.logger, "warning", warnings.append)
    run_id = str(uuid.uuid4())
    (results._results_dir(config) / f"{run_id}.json").mkdir(parents=True)

    with pytest.raises(ValueError, match="cannot be read"):
        load_run(run_id, config)
    assert list_runs(config) == []
    assert len(warnings) == 1 and "cannot be read" in warnings[0]


# ---------- compare ----------

def test_compare_two_runs(config):
    run_a = save_run(make_result([1.0, 2.0, 3.0]), config)
    run_b = save_run(make_result([2.0, 4.0, 6.0], ammeter="entes"), config)

    comparison = compare_runs(run_a, run_b, config)

    assert comparison["run_a"] == {"run_id": run_a, "ammeter": "greenlee"}
    assert comparison["run_b"] == {"run_id": run_b, "ammeter": "entes"}
    assert comparison["metrics"]["mean"] == {"a": 2.0, "b": 4.0, "difference": 2.0}
    assert comparison["metrics"]["max"] == {"a": 3.0, "b": 6.0, "difference": 3.0}
    assert comparison["metrics"]["std_dev"]["difference"] == pytest.approx(1.0)


def test_compare_with_missing_statistics(config):
    one_reading = save_run(make_result([2.0]), config)          # std_dev is None
    no_readings = save_run(make_result([None]), config)         # everything is None

    with_one = compare_runs(one_reading, one_reading, config)["metrics"]
    assert with_one["mean"] == {"a": 2.0, "b": 2.0, "difference": 0.0}
    assert with_one["std_dev"] == {"a": None, "b": None, "difference": None}

    with_none = compare_runs(one_reading, no_readings, config)["metrics"]
    assert all(metric["difference"] is None for metric in with_none.values())
