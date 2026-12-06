"""Sampling engine: take readings on a fixed schedule until the count or the duration limit."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from Ammeters.client import AmmeterError, logger

if TYPE_CHECKING:
    from .test_framework import Measurement

COUNT_LIMIT = "count_limit"
DURATION_LIMIT = "duration_limit"
_SLOT_EPSILON = 1e-9   # tolerance for float rounding when converting time * frequency to a slot


@dataclass(frozen=True)
class SampleAttempt:
    """One measurement attempt: its timing, and either the reading or the error."""
    slot: int                           # schedule slot number (0, 1, 2, ...)
    scheduled_s: float                  # planned start, seconds from test start
    started_s: float                    # actual start, seconds from test start
    latency_s: float                    # how long the attempt took
    measurement: Measurement | None     # the reading, if it succeeded
    error: str | None                   # the AmmeterError message, if it failed

    @property
    def timing_error_s(self) -> float:
        """How late the attempt started (actual - scheduled)."""
        return self.started_s - self.scheduled_s

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class SamplingResult:
    """Everything one sampling run produced."""
    ammeter: str
    attempts: tuple[SampleAttempt, ...]
    missed_slots: int                   # slots skipped because a reading ran past them
    duration_s: float                   # actual run time
    stop_reason: str                    # COUNT_LIMIT or DURATION_LIMIT

    @property
    def measurements(self) -> list[Measurement]:
        return [a.measurement for a in self.attempts if a.ok]

    @property
    def errors(self) -> list[str]:
        return [a.error for a in self.attempts if not a.ok]

    @property
    def attempted(self) -> int:
        return len(self.attempts)

    @property
    def successful(self) -> int:
        return len(self.measurements)

    @property
    def failed(self) -> int:
        return len(self.errors)


def run_sampling(ammeter: str, measure: Callable[[float], Measurement], count: int,
                 duration_s: float, frequency_hz: float, timeout_s: float,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> SamplingResult:
    """
    Take readings at fixed slots (start + k / frequency) until `count` attempts
    are made or no slot is left inside `duration_s`.

    measure(timeout) takes one reading; each gets min(timeout_s, time left).
    A failed reading (AmmeterError) is recorded and sampling continues.
    Slots that pass during a slow reading or a late wake-up are skipped and
    counted as missed. clock and sleep can be replaced in tests.
    """
    # Slots are counted with whole numbers: slot k is at k / frequency, and
    # slots 0 .. total_slots - 1 are inside the test (e.g. 1 s at 49 Hz -> 49).
    total_slots = math.ceil(duration_s * frequency_hz - _SLOT_EPSILON)
    start = clock()
    attempts: list[SampleAttempt] = []
    missed = 0
    slot = 0

    while True:
        if len(attempts) >= count:
            stop_reason = COUNT_LIMIT
            break
        if slot >= total_slots:
            stop_reason = DURATION_LIMIT
            break

        # Wait for the slot. Times are absolute (start + slot / frequency), so delays don't add up.
        wait = start + slot / frequency_hz - clock()
        if wait > 0:
            sleep(wait)
        started = clock() - start
        if started >= duration_s:           # woke after the deadline: no new reading
            missed += total_slots - slot    # the slots left before the deadline were missed
            stop_reason = DURATION_LIMIT
            break

        # Woke a whole slot (or more) late: use the latest slot that has started.
        latest = min(math.floor(started * frequency_hz + _SLOT_EPSILON), total_slots - 1)
        if latest > slot:
            missed += latest - slot
            slot = latest
        scheduled = slot / frequency_hz

        timeout = min(timeout_s, duration_s - started)
        try:
            measurement, error = measure(timeout), None
        except AmmeterError as e:
            measurement, error = None, str(e)
        ended = clock() - start
        attempts.append(SampleAttempt(slot, scheduled, started, ended - started,
                                      measurement, error))

        if len(attempts) >= count:
            continue                        # done - don't count skipped slots after the last attempt

        # Next slot = the first one that hasn't passed yet. The ones in between are missed,
        # but only those inside the test.
        next_slot = max(slot + 1, math.ceil(ended * frequency_hz - _SLOT_EPSILON))
        missed += max(0, min(next_slot, total_slots) - (slot + 1))
        slot = next_slot

    result = SamplingResult(ammeter, tuple(attempts), missed, clock() - start, stop_reason)
    logger.info(f"{ammeter}: sampling stopped ({stop_reason}) - {result.attempted} attempted, "
                f"{result.successful} ok, {result.failed} failed, {result.missed_slots} missed, "
                f"{result.duration_s:.2f} s")
    return result
