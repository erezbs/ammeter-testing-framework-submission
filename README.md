# Ammeter Testing Framework

A small Python framework that tests three emulated ammeters – **Greenlee**,
**ENTES** and **CIRCUTOR**. For each ammeter it takes a series of current
readings on a fixed schedule, calculates statistics, saves every run to a
JSON file, and can list and compare saved runs.

## Quick start

Requires **Python 3.10 or newer**. Check the version with the same interpreter
you use to create the virtual environment (`python --version`, then
`python -m venv .venv`).

```sh
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py                     # test every ammeter (~30 s)
python -m pytest -v                # run all tests
```

## Installation and dependencies

- **Python 3.10 or newer** (developed with Python 3.12; tested with Python 3.12 and 3.13).
- **Libraries installed** (`requirements.txt`):
  - `pyyaml` – reads `config/config.yaml`
  - `pytest` – runs the tests
- Everything else is the Python standard library (`socket`, `threading`,
  `statistics`, `json`, `uuid`, `argparse`, `logging`, ...).

The original `requirements.txt` also listed numpy, scipy, matplotlib, seaborn
and pandas. The code never uses them, so they were removed (the assignment asks
to minimize external dependencies).

### Verified platforms

| Platform | Python | Result |
|---|---|---|
| macOS 26.6 (Apple silicon) | 3.12.16 | 136 tests passed (final version); `main.py` and all CLI options checked |
| Linux | 3.13.5 | 124 tests passed; CLI and result-file checks completed. |
| Windows Server 2025 (GitHub Actions `windows-latest`) | 3.12.10 | 124 tests passed; `main.py` twice in a row, all CLI options and exit codes, UTF-8 output (`Ω`) and result files checked |

The Linux and Windows results come from an earlier version, before the final
change (stricter result-file checks); the final version was re-tested on macOS
only. Other operating system versions and configurations were not tested.

## Usage

| Command | What it does |
|---|---|
| `python main.py` | Starts the emulators, then tests and saves every configured ammeter, one after another, and prints one summary at the end |
| `python main.py --ammeter greenlee` | The same for one ammeter only |
| `python main.py --list` | Lists the saved runs, oldest first (no emulators are started) |
| `python main.py --compare RUN_ID_A RUN_ID_B` | Compares the statistics of two saved runs (no emulators are started) |
| `python main.py --config other.yaml` | Uses another config file (can be combined with the options above). A relative path is taken from the project root, not the current folder |
| `python main.py --help` | Shows all options |

While the tests run, one progress line per ammeter is logged
(`greenlee: sampling stopped ...`). After all ammeters, one summary is printed
(real output of `python main.py`):

```
==================== Test summary ====================
Plan: up to 20 readings, 10 s, 2 Hz, timeout 5 s per reading

Ammeter    Status    Attempted   OK Failed Missed  Duration  Stopped by
greenlee   COMPLETE         20   20      0      0    9.51 s  count_limit
entes      COMPLETE         20   20      0      0    9.51 s  count_limit
circutor   COMPLETE         20   20      0      0    9.50 s  count_limit

Statistics (successful readings only)
Ammeter            Mean       Median      Std dev          Min          Max
greenlee       0.1991 A     0.1042 A     0.2787 A     0.0208 A     1.0377 A
entes         51.1605 A    51.1061 A    31.2864 A     8.4550 A    99.5003 A
circutor       0.0285 A     0.0275 A     0.0142 A     0.0071 A     0.0601 A

Timing (all attempts, failed ones too)
Ammeter     Avg latency  Max latency  Max start delay
greenlee           2 ms         2 ms             5 ms
entes              2 ms         2 ms             5 ms
circutor           2 ms         2 ms             5 ms

Problems
none

Run IDs (use with --compare)
greenlee   c41c5da6-dac7-4eea-a9ac-018514618415
entes      70e732d6-e743-4eef-ac67-f85ae09165c0
circutor   dda03b51-08dc-4401-b7de-0508f36060fb

Result: 3 complete, 0 partial, 0 failed -> exit code 0
Status shows whether data was collected, not accuracy (no accuracy limits are defined).
```

**Status** describes data collection only, not accuracy (the assignment
defines no accuracy limits):

- `COMPLETE` – the run was saved, every reading succeeded and no slot was missed.
- `PARTIAL` – the run was saved and has at least one reading, but some readings
  failed or some slots were missed.
- `FAILED` – no successful reading, or the run could not be saved.

Stopping at the duration limit is normal and does not change the status.
**Timing** covers all attempts, failed ones too: *latency* is how long one
reading took, *start delay* is how late it started compared with its planned
time. **Problems** lists the original error messages (including save errors);
identical messages are shown once with a count, for example
`circutor: 2 x Ammeter on port 5003 timed out ...`.

A value that cannot be calculated (for example the standard deviation of a
single reading, or the timing of a run without attempts) is shown as `n/a`.

**Exit code:** `0` when everything worked. `1` for a bad config, an unknown
ammeter or run ID, a run that could not be saved, or an ammeter with no
successful reading (the other ammeters are still tested). Some failed readings
in a run are not an error by themselves (status `PARTIAL`) – they are recorded
in the result. `2` for invalid command-line options, for example `--list` together with
`--ammeter`, or `--compare` with only one run ID (the usage text is printed).

## Configuration

All settings are in `config/config.yaml`. They are checked when the program
starts; a wrong value gives a clear `Config error: ...` message.

```yaml
testing:
  sampling:
    measurements_count: 20        # maximum measurement attempts per run (failed attempts count too)
    total_duration_seconds: 10    # total test duration
    sampling_frequency_hz: 2      # measurements per second
  timeout_seconds: 5              # total time budget for one measurement, including retries

# Each emulator is started on this port and answers only this exact command.
ammeters:
  greenlee:
    port: 5001
    command: "MEASURE_GREENLEE -get_measurement"
  entes:
    port: 5002
    command: "MEASURE_ENTES -get_data"
  circutor:
    port: 5003
    command: "MEASURE_CIRCUTOR -get_measurement -current"

result_management:
  results_dir: "results"          # where test results are stored (relative to the project root)
```

The emulators only answer their exact command. The ammeters they emulate:

| Ammeter | Port | Command | Method |
|---|---|---|---|
| Greenlee | 5001 | `MEASURE_GREENLEE -get_measurement` | Ohm's law, I = V / R (1–10 V, 0.1–100 Ω) |
| ENTES | 5002 | `MEASURE_ENTES -get_data` | Hall effect, I = B × K (0.01–0.1 T, factor 500–2000) |
| CIRCUTOR | 5003 | `MEASURE_CIRCUTOR -get_measurement -current` | Rogowski coil, I = ∫V dt (10 samples of 0.1–1 V, step 0.001–0.01 s) |

## Assumptions and scope

The assignment defines no acceptance ranges, stability limits, minimum sample
size, test duration, sampling rate, common test conditions or reference values.
These choices were left to engineering judgment and are documented here.

- **Valid reading, not physical quality.** A reading is valid when the ammeter
  returns a complete, finite number within the time budget. The framework does
  not judge whether the value is physically correct.
- **No invented thresholds.** Without defined criteria, no pass/fail limits are
  applied to the values or their spread.
- **Default sampling settings.** 20 attempts were chosen for a short
  demonstration of the framework and its statistics, not because 20 samples are
  statistically sufficient. At 2 Hz they fit inside the 10 s limit (the last
  planned reading starts at 9.5 s), so a normal run ends by count; the duration
  is an upper bound for slow readings or missed slots. 0.5 s between readings is
  much longer than the measured latency of one reading in the recorded runs.
- **No separate short and long tests.** Count, duration and frequency are
  settings; a longer or denser test is another config file (`--config`).
- **No shared, controlled current.** Each emulator draws its own random inputs
  on every request and uses a different measuring method, and there is no
  reference value. The results therefore cannot be used to rank the ammeters by
  accuracy.
- **What the statistics are for.** Mean, median, standard deviation, min and max
  describe each run: the typical value and the spread. They help investigate
  outliers (for example a max far above the median) and compare runs over time
  (`--compare`). They are descriptive, not a verdict on accuracy, stability or a
  device pass/fail.
- **Run status** (`COMPLETE` / `PARTIAL` / `FAILED`) shows whether readings were
  collected and saved, not measurement quality.

## Architecture

```
main.py  (command line)
  │
  ├── starts the emulator servers ──────────────► Ammeters/*_Ammeter.py
  │                                                   (TCP servers, one thread each)
  └── AmmeterTestFramework  (src/testing/test_framework.py)
        ├── measure(name)  ──► Ammeters/client.py ──TCP──► emulator
        │                       one reading, one total time budget
        └── run_test(name) ──► src/testing/sampling.py
                                many measure() calls on a fixed schedule
  then:
  src/testing/analysis.py  ──► statistics of a run
  src/testing/results.py   ──► save / load / list / compare JSON run files
  src/testing/reporting.py ──► prints the summary, --list and --compare
                               (uses analysis.py and results.py; never main.py)
```

| Module | Responsibility |
|---|---|
| `main.py` | Command line and run order. Starts the emulators, runs and saves the tests, decides each run's status (complete / partial / failed) and the exit code |
| `Ammeters/base_ammeter.py` | Shared emulator server: answers its exact command with a measured current |
| `Ammeters/Greenlee_Ammeter.py`, `Entes_Ammeter.py`, `Circutor_Ammeter.py` | The three emulators (command and measurement formula) |
| `Ammeters/client.py` | Gets one reading over TCP within one total time budget; retries network errors; rejects empty, corrupted, non-numeric and infinite / NaN replies; raises `AmmeterError` |
| `src/testing/test_framework.py` | Unified API: `measure(name)` returns a `Measurement` for any ammeter; `run_test(name)` runs a sampling test with the config settings |
| `src/testing/sampling.py` | The sampling engine: fixed schedule, count / duration limits, failed and missed readings, result records |
| `src/testing/analysis.py` | `analyze(result)`: mean, median, sample standard deviation, min and max of the successful readings |
| `src/testing/results.py` | One JSON file per run: `save_run`, `load_run`, `list_runs`, `compare_runs` |
| `src/testing/reporting.py` | Console output only: the final summary, the `--list` and `--compare` output, and the timing and unit formatting they need. It decides nothing – the status and the exit code come from `main.py` |
| `src/utils/config.py` | Loads and checks `config.yaml` (`ConfigError` on a bad value) |
| `src/utils/logger.py` | Logging to `results/logs/` (all levels) and to the console (INFO and above) |
| `src/utils/Utils.py` | `generate_random_float`, used by the emulators |

**Why this structure.** Each module has one job, so a change stays in one place
and each part can be tested on its own: the client and the sampling engine with a
fake socket and a fake clock, analysis and storage without any network. All three
ammeters share one TCP client and the same `measure()` / `run_test()` API; only
port and command differ, and they come from `config.yaml`. A new emulated ammeter
needs its class, one entry in `EMULATOR_CLASSES` in `main.py`, and a config entry.
Plain functions and small dataclasses are used instead of class hierarchies or
plug-in systems, because the project does not need more.

## Execution flow (`python main.py`)

1. Read the command line (`argparse`).
2. Load and check `config/config.yaml`.
3. Start one emulator server per configured ammeter, each in its own background thread.
4. For each ammeter, one after another:
   1. `run_test(name)` – take readings at fixed times (every 1 / frequency seconds,
      counted from the start). Each reading gets only the time left in the test.
      A failed reading is recorded and the test continues. Times that pass while a
      slow reading is still running are counted as *missed*.
   2. Stop when `measurements_count` readings were taken or `total_duration_seconds`
      has passed, whichever comes first.
   3. `save_run()` – write the run to `results/<run_id>.json`.
5. `main.py` decides each run's status and the exit code; `reporting.py` prints
   one summary for all tested ammeters: status, readings, statistics
   (`analyze()`), timing, problems and run IDs.
6. Exit with code 0 or 1 (1 if any ammeter is `FAILED`).

`--list` and `--compare` only read the saved files – they never start the emulators.

## Result files

Every run is saved as its own file, `<results_dir>/<run_id>.json`, where the run
ID is a random UUID. A file is never overwritten. Real examples – one run for
each ammeter with the default settings – are in [`sample_results/`](sample_results/).

A result file contains (shortened – the real file has one entry per attempt):

```json
{
  "run_id": "f811e0d9-aec6-4908-b29a-1a6f1126c42e",
  "timestamp": "2026-12-03T23:01:26.861560+00:00",
  "ammeter": "greenlee",
  "config": {
    "sampling": {"measurements_count": 20, "total_duration_seconds": 10, "sampling_frequency_hz": 2},
    "timeout_seconds": 5,
    "ammeter": {"port": 5001, "command": "MEASURE_GREENLEE -get_measurement"}
  },
  "stop_reason": "count_limit",
  "duration_s": 9.50559449987486,
  "attempted": 20, "successful": 20, "failed": 0, "missed_slots": 0,
  "attempts": [
    {
      "slot": 0, "scheduled_s": 0.0, "started_s": 3.96e-06,
      "latency_s": 0.00113, "timing_error_s": 3.96e-06,
      "current_amps": 0.07861308765777521,
      "measured_at": "2026-12-04T01:01:17.356849+02:00",
      "error": null
    }
  ],
  "statistics": {
    "mean": 0.38676448493919174, "median": 0.08040528865050053,
    "std_dev": 1.0793692967473723, "min": 0.022321906527809122, "max": 4.917633857251872
  }
}
```

| Field | Meaning |
|---|---|
| `run_id`, `timestamp` | Unique run ID and when the run was saved (UTC) |
| `ammeter`, `config` | Which ammeter, and the settings used for this run |
| `stop_reason` | `count_limit` (enough readings) or `duration_limit` (time was up) |
| `duration_s` | How long the run took, in seconds |
| `attempted`, `successful`, `failed`, `missed_slots` | Counters for the run |
| `attempts` | One entry per reading: planned and actual start (seconds from the start), latency, lateness, and either the value (`current_amps`, `measured_at`) or the `error` |
| `statistics` | Mean, median, standard deviation, min and max in amps; `null` when not available |

## Running the tests

```sh
python -m pytest -v                    # all tests (~10 s)
python -m pytest -m smoke -v           # only the smoke tests
python -m pytest -m "not smoke" -v     # only the unit tests
```

| Test file | What it checks |
|---|---|
| `tests/test_smoke.py` | End to end: runs the real `main.py` with a short temporary config – every ammeter is tested and saved, two runs in a row work, `--ammeter`, `--list` and `--compare` work (without starting emulators), clear errors for unknown IDs and ammeters; plus a short sampling run on all three emulators |
| `tests/test_config.py` | Bad config values (infinity, NaN) and bad config files (a folder, not UTF-8) give a clear `ConfigError` |
| `tests/test_client.py` | The total time budget of one request (connect, send, read, retries), partial replies, invalid timeouts, and bad replies – with a fake clock and a fake socket, so nothing waits |
| `tests/test_measure.py` | `measure()` and its optional timeout |
| `tests/test_sampling.py` | `run_test()`: fixed schedule, count and duration limits, failed and missed readings, late wake-ups, no drift – with a fake clock |
| `tests/test_analysis.py` | The statistics, including no readings, one reading, and zero / negative values |
| `tests/test_results.py` | Saving, loading, listing and comparing runs; never overwriting a file; disk-full and invalid-file handling, including files with missing or wrong-type fields |
| `tests/test_main.py` | The exit code of `main.py`, and the final summary: status (complete / partial / failed), grouped errors and save errors, for one and for several ammeters |
| `tests/test_reporting.py` | The timing helper: average and max latency and max start delay over all attempts (failed ones too), `n/a` without attempts |

## Design decisions

- **One total time budget per reading.** `timeout_seconds` covers connecting,
  sending, reading the whole reply and any retries. This lets the sampling engine
  give each reading only the time left in the test.
- **Retry network errors only.** A refused connection or a timeout is retried
  (up to 3 tries) while the time budget allows. Bad data is not retried, because
  it is a real fault, not a timing problem.
- **One error type for ammeter failures.** Every failed reading raises
  `AmmeterError`; caller mistakes (unknown ammeter, invalid setting) raise
  `ValueError`. A bad config raises `ConfigError`.
- **Fixed sampling schedule.** Reading *k* is planned at `k / frequency` seconds
  from the start, so small delays do not add up. Times missed during a slow
  reading are skipped and counted, not caught up.
- **The same result shape for every ammeter** (`Measurement`, `SampleAttempt`,
  `SamplingResult` – small read-only dataclasses), so analysis and saving work
  the same way for all of them.
- **One JSON file per run.** Simple, readable, standard library only; a random
  UUID as the ID; files are created in "create only" mode, so nothing is ever
  overwritten.
- **Settings in one checked config file**, so a wrong value fails at start-up
  with a clear message instead of later.
- **Fast, reliable tests.** Timing code takes the clock and sleep function as
  parameters, so tests use a fake clock instead of real waiting.

### How retries stop

When an ammeter can't be reached (for example, the connection is refused), the
client tries again: up to 3 tries in total, with a 0.5 s wait between tries.
The retries stop when **either** of two independent conditions is met:

1. **The attempt limit is reached** – 3 tries have been made.
2. **The time budget is too small** – the time left in `timeout_seconds` is not
   more than the 0.5 s wait, so another try could not finish in time.

Each condition is covered by its own unit test in `tests/test_client.py`:

| Stopping condition | Test |
|---|---|
| Attempt limit | `test_gives_up_after_exactly_3_tries_when_time_remains` – every try is refused at once and plenty of time is left, so only the 3-try limit can stop the retries |
| Time budget | `test_retries_stop_when_the_budget_runs_out` and `test_budget_is_checked_again_right_before_sleeping` – time runs out before the 3rd try |

**Why both need separate tests:** in any single test, only the condition that is
reached *first* actually stops the retries. A test where time runs out first never
checks the attempt limit, and a test with plenty of time never checks the time
budget. Before the attempt-limit test was added, changing the limit to 2 or 5
tries made no test fail.

## Bugs fixed in the original code

| File | Problem | Fix |
|---|---|---|
| `main.py` | The requests were commented out and sent short commands (e.g. `MEASURE_GREENLEE`). Each emulator only answers its exact full command, so the reply was empty | Use the full commands (now in `config.yaml`) |
| `src/utils/logger.py` | The logger had no handlers and the default WARNING level, so nothing was written | Add file and console handlers |
| `Ammeters/base_ammeter.py` | Running `main.py` twice in a row failed with "Address already in use" (ports still in TIME_WAIT) | Set `SO_REUSEADDR` before `bind()` (`SO_EXCLUSIVEADDRUSE` on Windows) |
| `main.py` (Windows) | The Greenlee emulator prints "Ω". On Windows with piped or non-UTF-8 output this raised `UnicodeEncodeError` and killed the emulator | Use UTF-8 for the program output |
| `src/testing/test_framework.py` | `Dict` was used without being imported, so the module could not be imported | Fixed while building the framework |
| `Ammeters/client.py` | Printed the value but did not return it; read the reply with one `recv()` (a reply can arrive in parts); no timeout or error handling | Returns the value; reads until the emulator closes the connection; timeout, retries and clear errors |
| `config/config.yaml` | Sampling values were empty; the commented-out ammeter section had the wrong ports and the wrong CIRCUTOR command | Filled in and corrected |
| `README.md` | Wrong ports (5000–5002), wrong CIRCUTOR command, wrong file names | Rewritten (this file) |
| `requirements.txt` | Listed five libraries the code never uses | Only `pyyaml` and `pytest` |

The outdated starter example `examples/run_tests.py` was removed: the original
README said not to use it, and `main.py` does the same job.

## Assignment coverage

| Requirement | Status |
|---|---|
| Make `main.py` work and return data | Done |
| 1. Unified measurement API (Greenlee, ENTES, CIRCUTOR) | Done – `measure()`, `run_test()` |
| 2. Measurement sampling (count, duration, frequency) | Done – `sampling.py` |
| 3. Result analysis (mean, median, std dev, min, max) | Done – `analysis.py` |
| 3. Bonus: performance consistency evaluation | No dedicated evaluation. Related data only: per-run timing in the summary (average / max latency, max start delay) and the standard deviation of the readings |
| 4. Result management (run ID, metadata, history, comparison) | Done – `results.py` |
| Error handling | Done – client, config, sampling and saving |
| Bonus: configuration-driven testing | Done – all settings in `config.yaml` |
| Bonus: accuracy assessment, visualization, error simulation | Not implemented |

## Known limitations

- Ammeters are tested one after another, so `python main.py` takes about 30 s
  with the default settings.
- Timing is best effort, not real time: it depends on the operating system's
  scheduling and timer resolution. In the default runs, readings started at most
  about 5 ms late on macOS and about 16 ms late on Windows, with no missed slots.
- The console also shows log lines and the emulators' own prints while the
  tests run; the summary is printed last, after them.
- Saved result files are only partly checked when read back (valid JSON,
  required fields and their basic types, run ID matching the file name, numeric
  statistics). Files that fail these checks are skipped by `--list` with a
  warning. A file changed outside the program can still contain inconsistencies
  that are not detected, for example statistics that do not match the readings.

## AI Usage

AI tools were used to support the development process:

- **Claude Code** – assisted with code implementation and testing.
- **ChatGPT** – supported requirements analysis, design discussions, code reviews, and evaluation of test coverage.

I directed the development process, evaluated the proposed solutions, and made the final design and implementation decisions.
