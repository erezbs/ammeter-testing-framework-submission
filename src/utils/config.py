import math
from pathlib import Path
from typing import Any, Dict

import yaml

# Project root = two folders up from this file (src/utils/config.py).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "config.yaml"


class ConfigError(Exception):
    """Raised when the config file is missing, not valid YAML, or has a bad value."""


def load_config(config_path: str | Path = DEFAULT_CONFIG_PATH) -> Dict:
    """
    Load the YAML config file, check it, and return it as a dict.

    A relative path is resolved from the project root, so this works
    no matter which folder the program is started from.
    Raises ConfigError with a clear message if anything is wrong.
    """
    path = Path(config_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path

    try:
        with open(path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
    except FileNotFoundError as e:
        raise ConfigError(f"Config file not found: {path}") from e
    except OSError as e:
        # e.g. the path is a folder (IsADirectoryError on macOS/Linux,
        # PermissionError on Windows) or the file can't be read.
        raise ConfigError(f"Cannot read config file: {path} ({e.strerror or e})") from e
    except UnicodeDecodeError as e:
        raise ConfigError(f"Config file is not valid UTF-8 text: {path}") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"Config file is not valid YAML: {path}\n{e}") from e

    if not isinstance(config, dict):
        raise ConfigError(f"Config file is empty or not a mapping: {path}")

    _validate(config)
    return config


def _get(config: Dict, key_path: str) -> Any:
    """Read a nested value such as 'testing.sampling.measurements_count'."""
    value = config
    for key in key_path.split('.'):
        if not isinstance(value, dict) or value.get(key) is None:
            raise ConfigError(f"Missing config value: {key_path}")
        value = value[key]
    return value


def _positive_number(config: Dict, key_path: str) -> None:
    value = _get(config, key_path)
    # bool is a subclass of int in Python, so exclude it explicitly.
    # isfinite rejects inf, -inf and nan (YAML .inf / -.inf / .nan): e.g. a
    # frequency of inf would mean 1 / inf = 0 s between samples, and nan
    # passes "<= 0" because every comparison with nan is False.
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0):
        raise ConfigError(f"{key_path} must be a positive, finite number, got {value!r}")


def _validate(config: Dict) -> None:
    """Check every value the program needs. Raise ConfigError on the first problem."""
    # Sampling
    count = _get(config, "testing.sampling.measurements_count")
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ConfigError(
            f"testing.sampling.measurements_count must be a positive whole number, got {count!r}")
    _positive_number(config, "testing.sampling.total_duration_seconds")
    _positive_number(config, "testing.sampling.sampling_frequency_hz")
    _positive_number(config, "testing.timeout_seconds")

    # Ammeters
    ammeters = _get(config, "ammeters")
    if not isinstance(ammeters, dict) or not ammeters:
        raise ConfigError("ammeters must list at least one ammeter")
    for name in ammeters:
        port = _get(config, f"ammeters.{name}.port")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ConfigError(f"ammeters.{name}.port must be a whole number 1-65535, got {port!r}")
        command = _get(config, f"ammeters.{name}.command")
        if not isinstance(command, str) or not command.strip():
            raise ConfigError(f"ammeters.{name}.command must be a non-empty text, got {command!r}")

    # Result management
    results_dir = _get(config, "result_management.results_dir")
    if not isinstance(results_dir, str) or not results_dir.strip():
        raise ConfigError(
            f"result_management.results_dir must be a non-empty text, got {results_dir!r}")
