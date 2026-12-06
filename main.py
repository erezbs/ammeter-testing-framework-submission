import argparse
import sys
import threading
import time

from Ammeters.Circutor_Ammeter import CircutorAmmeter
from Ammeters.Entes_Ammeter import EntesAmmeter
from Ammeters.Greenlee_Ammeter import GreenleeAmmeter
from src.testing.reporting import print_final_summary, print_runs, print_comparison
from src.testing.results import save_run
from src.testing.test_framework import AmmeterTestFramework
from src.utils.config import ConfigError, DEFAULT_CONFIG_PATH

# Short pause so the servers are usually ready before the first request.
# If one is not ready yet, the client's retry covers it.
STARTUP_WAIT_SECONDS = 0.5

# Links each ammeter name in config.yaml to its emulator class.
EMULATOR_CLASSES = {
    "greenlee": GreenleeAmmeter,
    "entes": EntesAmmeter,
    "circutor": CircutorAmmeter,
}


def run_emulator(ammeter):
    """Run one emulator server. If it cannot start (e.g. the port is used by
    another program), print one clear line instead of a thread traceback."""
    try:
        ammeter.start_server()
    except OSError as e:
        print(f"{type(ammeter).__name__}: could not start on port {ammeter.port}: {e}")


def parse_args(argv=None):
    """Read the command line. Without options, every configured ammeter is tested."""
    parser = argparse.ArgumentParser(description="Ammeter testing framework")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH,
                        help="config file (default: config/config.yaml)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ammeter", help="test only this ammeter")
    mode.add_argument("--list", action="store_true", help="list saved runs (no emulators)")
    mode.add_argument("--compare", nargs=2, metavar=("RUN_ID_A", "RUN_ID_B"),
                      help="compare two saved runs (no emulators)")
    return parser.parse_args(argv)


def start_emulators(framework, names):
    """Start one emulator thread per ammeter name, on its configured port."""
    for name in names:
        emulator = EMULATOR_CLASSES[name](framework.ammeters[name]["port"])
        threading.Thread(target=run_emulator, args=(emulator,), daemon=True).start()
    time.sleep(STARTUP_WAIT_SECONDS)


def status(result, saved):
    """COMPLETE, PARTIAL or FAILED. Describes data collection only, not accuracy.
    Stopping at the duration limit is normal and does not change the status."""
    if result.successful == 0 or not saved:
        return "FAILED"
    if result.failed or result.missed_slots:
        return "PARTIAL"
    return "COMPLETE"


def run_tests(framework, names):
    """Start the emulators, then test and save each ammeter, one after another,
    and print one summary at the end.
    Returns False if any run could not be saved or had no successful reading."""
    start_emulators(framework, names)
    runs = []
    for name in names:
        result = framework.run_test(name)
        try:
            run_id, save_error = save_run(result, framework.config), None
        except OSError as e:
            run_id, save_error = None, str(e)
        runs.append((result, run_id, save_error, status(result, saved=run_id is not None)))
    all_ok = all(state != "FAILED" for _, _, _, state in runs)
    print_final_summary(framework.config, runs, exit_code=0 if all_ok else 1)
    return all_ok


def main(argv=None):
    """Run the chosen command. Returns the exit code: 0 = OK, 1 = error."""
    args = parse_args(argv)
    try:
        framework = AmmeterTestFramework(args.config)
    except ConfigError as e:
        print(f"Config error: {e}")
        return 1

    if args.list:
        print_runs(framework.config)
        return 0

    if args.compare:
        try:
            print_comparison(framework.config, *args.compare)
        except (FileNotFoundError, ValueError) as e:   # unknown or invalid run ID / file
            print(f"Error: {e}")
            return 1
        return 0

    names = [args.ammeter] if args.ammeter else framework.ammeter_names
    known = [name for name in framework.ammeter_names if name in EMULATOR_CLASSES]
    unknown = [name for name in names if name not in known]
    if unknown:
        print(f"Unknown ammeter(s): {unknown}. Known ammeters: {known}")
        return 1
    return 0 if run_tests(framework, names) else 1


if __name__ == "__main__":
    # Fix: on Windows, output that is piped or sent to a non-UTF-8 console uses a
    # character set without symbols like 'Ω' (printed by the Greenlee emulator).
    # The print then raises UnicodeEncodeError inside the server loop and kills
    # the emulator. Forcing UTF-8 makes printing safe on every OS.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
