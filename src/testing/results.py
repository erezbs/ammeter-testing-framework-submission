"""Save, load, list and compare test runs - one JSON file per run."""
import json
import uuid
from datetime import datetime, timezone

from Ammeters.client import logger
from .analysis import analyze
from ..utils.config import PROJECT_ROOT

STAT_NAMES = ["mean", "median", "std_dev", "min", "max"]
REQUIRED_KEYS = ["run_id", "timestamp", "ammeter", "statistics"]
TEXT_KEYS = ["run_id", "timestamp", "ammeter"]


def _results_dir(config):
    """The configured results folder; a relative path is taken from the project root."""
    return PROJECT_ROOT / config["result_management"]["results_dir"]


def _read_run_file(path):
    """Read one result file. FileNotFoundError if missing, ValueError if not a valid result."""
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"No saved run with ID {path.stem} in {path.parent}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"Result file {path} is not a valid result: {e}") from e
    except OSError as e:   # e.g. a folder named <id>.json, or no permission to read
        raise ValueError(f"Result file {path} is not a valid result: cannot be read "
                         f"({type(e).__name__})") from e

    if (not isinstance(run, dict) or not all(key in run for key in REQUIRED_KEYS)
            or not isinstance(run["statistics"], dict)):
        raise ValueError(f"Result file {path} is not a valid result: missing data")

    # The text fields must be non-empty text, and the ID must match the file name.
    if not all(isinstance(run[key], str) and run[key].strip() for key in TEXT_KEYS):
        raise ValueError(f"Result file {path} is not a valid result: invalid run_id, "
                         f"timestamp or ammeter")
    if run["run_id"] != path.stem:
        raise ValueError(f"Result file {path} is not a valid result: run_id does not match "
                         f"the file name")

    # Every metric must exist and be a number or None (bool is an int subclass - reject it).
    statistics = run["statistics"]
    if not all(name in statistics and (statistics[name] is None or (
            isinstance(statistics[name], (int, float)) and not isinstance(statistics[name], bool)))
            for name in STAT_NAMES):
        raise ValueError(f"Result file {path} is not a valid result: invalid statistics")
    return run


def save_run(result, config):
    """Save one sampling run to <results_dir>/<run_id>.json and return the run ID."""
    run_id = str(uuid.uuid4())
    run = {
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),   # UTC, so runs sort correctly
        "ammeter": result.ammeter,
        "config": {
            "sampling": config["testing"]["sampling"],
            "timeout_seconds": config["testing"]["timeout_seconds"],
            "ammeter": config["ammeters"][result.ammeter],
        },
        "stop_reason": result.stop_reason,
        "duration_s": result.duration_s,
        "attempted": result.attempted,
        "successful": result.successful,
        "failed": result.failed,
        "missed_slots": result.missed_slots,
        "attempts": [
            {
                "slot": a.slot,
                "scheduled_s": a.scheduled_s,
                "started_s": a.started_s,
                "latency_s": a.latency_s,
                "timing_error_s": a.timing_error_s,
                "current_amps": a.measurement.current_amps if a.ok else None,
                "measured_at": a.measurement.timestamp.isoformat() if a.ok else None,
                "error": a.error,
            }
            for a in result.attempts
        ],
        "statistics": analyze(result),
    }
    text = json.dumps(run, indent=2)   # prepare the whole content before creating the file

    folder = _results_dir(config)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{run_id}.json"
    created = False
    try:
        with open(path, "x", encoding="utf-8") as f:   # "x" = create only, never overwrite
            created = True
            f.write(text)
    except FileExistsError:
        raise FileExistsError(f"A result file for run {run_id} already exists: {path}") from None
    except OSError as e:
        if created:                    # only remove a half-written file this save created
            path.unlink(missing_ok=True)
        raise OSError(f"Could not save run {run_id} to {path}: {e.strerror or e}") from e
    return run_id


def load_run(run_id, config):
    """Return the saved run with this ID as a dictionary."""
    try:
        run_id = str(uuid.UUID(run_id))   # only real run IDs - this also blocks paths like "../x"
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"Invalid run ID: {run_id!r}") from None
    return _read_run_file(_results_dir(config) / f"{run_id}.json")


def list_runs(config, ammeter=None):
    """Short summaries of the saved runs, oldest first. Invalid files are skipped with a warning."""
    summaries = []
    for path in _results_dir(config).glob("*.json"):
        try:
            run = _read_run_file(path)
        except ValueError as e:
            logger.warning(f"Skipping invalid result file: {e}")
            continue
        # The list also shows these two fields (every saved run has them).
        stop_reason, successful = run.get("stop_reason"), run.get("successful")
        if (not isinstance(stop_reason, str) or not stop_reason.strip()
                or not isinstance(successful, int) or isinstance(successful, bool)
                or successful < 0):
            logger.warning(f"Skipping invalid result file: Result file {path} is not a valid "
                           f"result: invalid stop_reason or successful")
            continue
        if ammeter is None or run["ammeter"] == ammeter:
            summaries.append({
                "run_id": run["run_id"],
                "timestamp": run["timestamp"],
                "ammeter": run["ammeter"],
                "stop_reason": run.get("stop_reason"),
                "successful": run.get("successful"),
            })
    return sorted(summaries, key=lambda summary: summary["timestamp"])


def compare_runs(run_id_a, run_id_b, config):
    """Compare the statistics of two saved runs: the value in A, in B, and B - A."""
    run_a = load_run(run_id_a, config)
    run_b = load_run(run_id_b, config)

    metrics = {}
    for name in STAT_NAMES:
        value_a = run_a["statistics"].get(name)
        value_b = run_b["statistics"].get(name)
        difference = None if value_a is None or value_b is None else value_b - value_a
        metrics[name] = {"a": value_a, "b": value_b, "difference": difference}

    return {
        "run_a": {"run_id": run_a["run_id"], "ammeter": run_a["ammeter"]},
        "run_b": {"run_id": run_b["run_id"], "ammeter": run_b["ammeter"]},
        "metrics": metrics,
    }
