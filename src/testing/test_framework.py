from dataclasses import dataclass
from datetime import datetime
from Ammeters.client import request_current_from_ammeter, validate_timeout
from ..utils.config import load_config, DEFAULT_CONFIG_PATH
from .sampling import run_sampling, SamplingResult


@dataclass(frozen=True)
class Measurement:
    """One current reading - the same shape for every ammeter."""
    ammeter: str          # name from config.yaml, e.g. "greenlee"
    current_amps: float   # current in amperes
    timestamp: datetime   # when received (local time with UTC offset)


class AmmeterTestFramework:
    """Unified measurement API: measure any ammeter by name; settings come from config.yaml."""

    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self.config = load_config(config_path)
        self.ammeters = self.config["ammeters"]
        self.timeout = self.config["testing"]["timeout_seconds"]

    @property
    def ammeter_names(self) -> list[str]:
        """Ammeter names from the config, e.g. ['greenlee', 'entes', 'circutor']."""
        return list(self.ammeters)

    def measure(self, ammeter_name: str, timeout: float | None = None) -> Measurement:
        """
        Take one reading from the named ammeter.

        timeout: optional budget in seconds, capped at the configured timeout.
        Raises ValueError (unknown name, bad timeout) or AmmeterError (no valid reading).
        """
        settings = self.ammeters.get(ammeter_name)
        if settings is None:
            raise ValueError(
                f"Unknown ammeter {ammeter_name!r}. Known ammeters: {self.ammeter_names}")

        if timeout is None:
            budget = self.timeout
        else:
            # Validate first: min() with nan is unpredictable.
            budget = min(validate_timeout(timeout), self.timeout)

        command = settings["command"].encode('utf-8')   # YAML gives text; the socket needs bytes
        current = request_current_from_ammeter(settings["port"], command, timeout=budget)
        return Measurement(
            ammeter=ammeter_name,
            current_amps=current,
            timestamp=datetime.now().astimezone(),
        )

    def run_test(self, ammeter_type: str) -> SamplingResult:
        """
        Sample one ammeter with the config's count, duration and frequency.

        Raises ValueError for an unknown name, before any reading.
        """
        if ammeter_type not in self.ammeters:
            raise ValueError(
                f"Unknown ammeter {ammeter_type!r}. Known ammeters: {self.ammeter_names}")

        sampling = self.config["testing"]["sampling"]
        return run_sampling(
            ammeter_type,
            measure=lambda timeout: self.measure(ammeter_type, timeout=timeout),
            count=sampling["measurements_count"],
            duration_s=sampling["total_duration_seconds"],
            frequency_hz=sampling["sampling_frequency_hz"],
            timeout_s=self.timeout,
        )
