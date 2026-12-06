"""
Unit tests for load_config(): bad values and bad files must raise a clear
ConfigError instead of being accepted or crashing the program.

Run:  pytest tests/test_config.py -v
"""
import pytest

from src.utils.config import load_config, ConfigError, DEFAULT_CONFIG_PATH

VALID_CONFIG = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")

# The config keys that must be positive numbers, with their value in config.yaml.
NUMBER_KEYS = [
    ("total_duration_seconds", "total_duration_seconds: 10"),
    ("sampling_frequency_hz", "sampling_frequency_hz: 2"),
    ("timeout_seconds", "timeout_seconds: 5 "),
]
# How YAML writes infinity, minus infinity and "not a number".
NOT_FINITE = [".inf", "-.inf", ".nan"]


def write_config(tmp_path, text: str, name: str = "config.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_real_config_loads():
    config = load_config()
    assert config["ammeters"]


@pytest.mark.parametrize("key, line", NUMBER_KEYS, ids=[key for key, _ in NUMBER_KEYS])
@pytest.mark.parametrize("value", NOT_FINITE, ids=["inf", "minus_inf", "nan"])
def test_non_finite_number_is_rejected(tmp_path, key, line, value):
    # e.g. sampling_frequency_hz: .inf  ->  time between samples = 1 / inf = 0
    bad_line = line.replace(line.split(": ")[1].strip(), value)
    assert line in VALID_CONFIG, f"test setup: {line!r} not found in config.yaml"
    path = write_config(tmp_path, VALID_CONFIG.replace(line, bad_line))

    with pytest.raises(ConfigError, match=f"{key} must be a positive, finite number"):
        load_config(path)


def test_directory_instead_of_file_is_rejected(tmp_path):
    # tmp_path itself is a folder, not a file.
    with pytest.raises(ConfigError, match="Cannot read config file"):
        load_config(tmp_path)


def test_file_that_is_not_utf8_text_is_rejected(tmp_path):
    path = tmp_path / "config.yaml"
    # 0xE9 is 'é' in Latin-1, but not valid on its own in UTF-8.
    path.write_bytes(VALID_CONFIG.encode("utf-8") + b"# caf\xe9\n")

    with pytest.raises(ConfigError, match="not valid UTF-8 text"):
        load_config(path)
