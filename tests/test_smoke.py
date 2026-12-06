"""
Smoke tests: quick end-to-end checks that the project still works.

They run the real main.py as a separate process, the same way a person would,
with a short temporary config (2 readings per ammeter, results in a temp folder),
so a PR that breaks main.py, the emulators, client, sampling or results is caught.

Run locally:  pytest -m smoke -v
"""
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

from main import EMULATOR_CLASSES, run_emulator
from src.testing.sampling import COUNT_LIMIT
from src.testing.test_framework import AmmeterTestFramework
from src.utils.config import load_config
from tests.test_main import summary_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAIN_TIMEOUT_SECONDS = 60
AMMETERS = ["greenlee", "entes", "circutor"]

# A line of the "Run IDs" section of the summary, e.g. "greenlee   c2b463b9-118c-..."
RUN_ID_LINE = re.compile(r"^(\w+) +([0-9a-f-]{36})$", re.MULTILINE)

SMOKE_CONFIG = """\
testing:
  sampling:
    measurements_count: 2
    total_duration_seconds: 1
    sampling_frequency_hz: 4
  timeout_seconds: 1
ammeters:
  greenlee:
    port: 5111
    command: "MEASURE_GREENLEE -get_measurement"
  entes:
    port: 5112
    command: "MEASURE_ENTES -get_data"
  circutor:
    port: 5113
    command: "MEASURE_CIRCUTOR -get_measurement -current"
result_management:
  results_dir: "{results_dir}"
"""


@pytest.fixture
def smoke_config(tmp_path):
    """A short config whose results go into a temporary folder. Returns its path."""
    path = tmp_path / "config.yaml"
    path.write_text(SMOKE_CONFIG.format(results_dir=(tmp_path / "results").as_posix()),
                    encoding="utf-8")
    return path


def run_main(config_path, *args) -> subprocess.CompletedProcess:
    """Run main.py with the given config and options, and capture everything it prints."""
    return subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "main.py"), "--config", str(config_path), *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=MAIN_TIMEOUT_SECONDS,
    )


def output_of(result) -> str:
    return f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"


def assert_tests_succeeded(result, names) -> list[str]:
    """main.py must exit cleanly with a summary row per ammeter. Returns the run IDs."""
    output = output_of(result)
    assert result.returncode == 0, f"main.py exited with code {result.returncode}\n{output}"
    assert "Traceback" not in output, f"main.py printed a traceback\n{output}"
    assert result.stdout.count("Test summary") == 1, output
    for name in names:
        # name, status, attempted, ok, failed
        assert summary_row(result.stdout, name)[:5] == [name, "COMPLETE", "2", "2", "0"], output
    run_ids = RUN_ID_LINE.findall(result.stdout)
    assert [name for name, _ in run_ids] == names, output
    assert all(uuid.UUID(run_id) for _, run_id in run_ids), output
    assert f"{len(names)} complete, 0 partial, 0 failed -> exit code 0" in result.stdout, output
    return [run_id for _, run_id in run_ids]


@pytest.mark.smoke
def test_config_loads():
    config = load_config()
    assert config["ammeters"], "config.yaml lists no ammeters"


@pytest.mark.smoke
def test_main_tests_and_saves_every_ammeter(smoke_config):
    run_ids = assert_tests_succeeded(run_main(smoke_config), AMMETERS)

    saved = sorted(p.stem for p in (smoke_config.parent / "results").glob("*.json"))
    assert saved == sorted(run_ids)


@pytest.mark.smoke
def test_main_can_run_twice_in_a_row(smoke_config):
    # Guards against the "Address already in use" restart bug coming back.
    assert_tests_succeeded(run_main(smoke_config), AMMETERS)
    assert_tests_succeeded(run_main(smoke_config), AMMETERS)


@pytest.mark.smoke
def test_main_tests_one_ammeter(smoke_config):
    result = run_main(smoke_config, "--ammeter", "entes")

    assert_tests_succeeded(result, ["entes"])
    assert summary_row(result.stdout, "greenlee") is None


@pytest.mark.smoke
def test_list_and_compare_do_not_start_emulators(smoke_config):
    run_a, run_b = assert_tests_succeeded(run_main(smoke_config), AMMETERS)[:2]

    listing = run_main(smoke_config, "--list")
    comparison = run_main(smoke_config, "--compare", run_a, run_b)

    assert listing.returncode == 0 and run_a in listing.stdout and run_b in listing.stdout
    assert comparison.returncode == 0 and "mean" in comparison.stdout
    for result in (listing, comparison):
        assert "is running on port" not in result.stdout, output_of(result)


@pytest.mark.smoke
def test_clear_errors_for_unknown_run_and_ammeter(smoke_config):
    unknown_run = run_main(smoke_config, "--compare", str(uuid.uuid4()), str(uuid.uuid4()))
    unknown_ammeter = run_main(smoke_config, "--ammeter", "fluke")

    assert unknown_run.returncode == 1 and "Error: No saved run" in unknown_run.stdout
    assert unknown_ammeter.returncode == 1 and "Unknown ammeter(s): ['fluke']" in unknown_ammeter.stdout
    assert "Traceback" not in unknown_run.stdout + unknown_run.stderr + unknown_ammeter.stderr


# A short sampling run on all three real emulators (test ports, ~1 s per ammeter).
SAMPLING_CONFIG = """\
testing:
  sampling:
    measurements_count: 3
    total_duration_seconds: 2
    sampling_frequency_hz: 2
  timeout_seconds: 1
ammeters:
  greenlee:
    port: 6201
    command: "MEASURE_GREENLEE -get_measurement"
  entes:
    port: 6202
    command: "MEASURE_ENTES -get_data"
  circutor:
    port: 6203
    command: "MEASURE_CIRCUTOR -get_measurement -current"
result_management:
  results_dir: "results"
"""


@pytest.mark.smoke
def test_run_test_samples_every_real_emulator(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(SAMPLING_CONFIG, encoding="utf-8")
    framework = AmmeterTestFramework(config_path)

    for name, settings in framework.ammeters.items():
        emulator = EMULATOR_CLASSES[name](settings["port"])
        threading.Thread(target=run_emulator, args=(emulator,), daemon=True).start()
    time.sleep(0.3)

    for name in framework.ammeter_names:
        result = framework.run_test(name)
        assert (result.attempted, result.successful, result.failed) == (3, 3, 0), result.errors
        assert result.stop_reason == COUNT_LIMIT
        assert all(m.ammeter == name for m in result.measurements)
