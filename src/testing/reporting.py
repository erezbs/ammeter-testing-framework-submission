"""Console reporting: format and print results. Decides nothing - the status of
each run and the exit code come from main.py."""
from collections import Counter
from statistics import mean

from src.testing.analysis import analyze
from src.testing.results import list_runs, compare_runs


def amps(value):
    """A value in amps, or "n/a" when it is not available (None)."""
    return "n/a" if value is None else f"{value:.4f} A"


def ms(value):
    """A time in milliseconds, or "n/a" when it is not available (None)."""
    return "n/a" if value is None else f"{value * 1000:.0f} ms"


def timing(result):
    """Average and max latency, and max start delay, over all attempts
    (failed ones too). All None when there was no attempt."""
    if not result.attempts:
        return None, None, None
    latencies = [a.latency_s for a in result.attempts]
    return mean(latencies), max(latencies), max(a.timing_error_s for a in result.attempts)


def print_final_summary(config, runs, exit_code):
    """Print one summary for all tested ammeters.
    runs: list of (result, run_id or None, save error or None, status).
    exit_code: decided by main.py; only printed here."""
    sampling = config["testing"]["sampling"]
    print("\n==================== Test summary ====================")
    print(f"Plan: up to {sampling['measurements_count']} readings, "
          f"{sampling['total_duration_seconds']} s, {sampling['sampling_frequency_hz']} Hz, "
          f"timeout {config['testing']['timeout_seconds']} s per reading")

    print(f"\n{'Ammeter':<10} {'Status':<9} {'Attempted':>9} {'OK':>4} {'Failed':>6} "
          f"{'Missed':>6} {'Duration':>9}  Stopped by")
    for result, _, _, state in runs:
        print(f"{result.ammeter:<10} {state:<9} {result.attempted:>9} {result.successful:>4} "
              f"{result.failed:>6} {result.missed_slots:>6} {result.duration_s:>7.2f} s  "
              f"{result.stop_reason}")

    print("\nStatistics (successful readings only)")
    print(f"{'Ammeter':<10}" + "".join(f"{name:>13}" for name in
                                       ("Mean", "Median", "Std dev", "Min", "Max")))
    for result, _, _, _ in runs:
        stats = analyze(result)
        print(f"{result.ammeter:<10}" + "".join(f"{amps(stats[key]):>13}" for key in
                                                ("mean", "median", "std_dev", "min", "max")))

    print("\nTiming (all attempts, failed ones too)")
    print(f"{'Ammeter':<10} {'Avg latency':>12} {'Max latency':>12} {'Max start delay':>16}")
    for result, _, _, _ in runs:
        avg_latency, max_latency, max_delay = timing(result)
        print(f"{result.ammeter:<10} {ms(avg_latency):>12} {ms(max_latency):>12} "
              f"{ms(max_delay):>16}")

    print("\nProblems")
    problems = []
    for result, _, save_error, _ in runs:
        name = result.ammeter
        if save_error:
            problems.append(f"{name}: could not save the run - {save_error}")
        if result.successful == 0:
            problems.append(f"{name}: no successful readings")
        for error, count in Counter(result.errors).most_common():
            problems.append(f"{name}: {count} x {error}")
        if result.missed_slots:
            problems.append(f"{name}: {result.missed_slots} sampling slot(s) missed")
    for line in problems or ["none"]:
        print(line)

    print("\nRun IDs (use with --compare)")
    for result, run_id, _, _ in runs:
        print(f"{result.ammeter:<10} {run_id or '(not saved)'}")

    states = [state for _, _, _, state in runs]
    print(f"\nResult: {states.count('COMPLETE')} complete, {states.count('PARTIAL')} partial, "
          f"{states.count('FAILED')} failed -> exit code {exit_code}")
    print("Status shows whether data was collected, not accuracy "
          "(no accuracy limits are defined).")


def print_runs(config):
    """Print one line per saved run, oldest first."""
    runs = list_runs(config)
    if not runs:
        print("No saved runs.")
    for run in runs:
        when = run["timestamp"][:19].replace("T", " ")
        print(f"{when} UTC  {run['ammeter']:<9} {run['successful']} ok  "
              f"{run['stop_reason']:<15} {run['run_id']}")


def print_comparison(config, run_id_a, run_id_b):
    """Print the statistics of two saved runs side by side, and the difference."""
    comparison = compare_runs(run_id_a, run_id_b, config)
    print(f"A: {comparison['run_a']['run_id']} ({comparison['run_a']['ammeter']})")
    print(f"B: {comparison['run_b']['run_id']} ({comparison['run_b']['ammeter']})")
    print(f"{'':<8} {'A':>14} {'B':>14} {'B - A':>14}")
    for name, metric in comparison["metrics"].items():
        print(f"{name:<8} {amps(metric['a']):>14} {amps(metric['b']):>14} "
              f"{amps(metric['difference']):>14}")
