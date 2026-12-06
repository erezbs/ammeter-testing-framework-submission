import math
import time
from socket import socket, AF_INET, SOCK_STREAM

from src.utils.logger import TestLogger

DEFAULT_TIMEOUT_SECONDS = 5.0
MAX_ATTEMPTS = 3              # network errors are retried up to 3 tries in total ...
RETRY_DELAY_SECONDS = 0.5     # ... with this wait between tries

logger = TestLogger("ammeter_client")


class AmmeterError(Exception):
    """Raised when a current measurement cannot be read from an ammeter."""


def validate_timeout(timeout) -> float:
    """Return timeout as a float; ValueError unless it is positive and finite."""
    # bool is a subclass of int, so reject it explicitly.
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(f"timeout must be a positive, finite number of seconds, got {timeout!r}")
    return float(timeout)


def _time_left(deadline: float) -> float:
    """Seconds until the deadline; TimeoutError if none is left."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("communication deadline reached")
    return remaining


def _read_reply_once(port: int, command: bytes, deadline: float) -> bytes:
    """One attempt: connect, send, read until EOF. Each step gets only the time left.
    Network problems raise OSError (e.g. ConnectionRefusedError, TimeoutError)."""
    with socket(AF_INET, SOCK_STREAM) as s:
        s.settimeout(_time_left(deadline))
        s.connect(('localhost', port))

        s.settimeout(_time_left(deadline))
        s.sendall(command)

        # Read until the ammeter closes the connection (recv returns b'').
        # A timeout here ends the attempt, so a partial reply is never returned.
        chunks = []
        while True:
            try:
                s.settimeout(_time_left(deadline))
                chunk = s.recv(1024)
            except TimeoutError as e:
                reason = "incomplete reply received - discarded" if chunks else "no reply received"
                raise TimeoutError(reason) from e
            if not chunk:
                break
            chunks.append(chunk)
        return b''.join(chunks)


def _describe_network_error(error: OSError, port: int, timeout: float) -> str:
    """One clear message for a network error."""
    if isinstance(error, ConnectionRefusedError):
        return f"Cannot connect to ammeter on port {port} - is it running?"
    if isinstance(error, TimeoutError):
        return f"Ammeter on port {port} timed out (time budget {timeout} s): {error}"
    return f"Network error with ammeter on port {port}: {error}"


def _read_reply_with_retry(port: int, command: bytes, timeout: float) -> bytes:
    """Read the reply, retrying network errors within ONE time budget.
    A retry starts only if more than RETRY_DELAY_SECONDS are left."""
    deadline = time.monotonic() + timeout
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return _read_reply_once(port, command, deadline)
        except OSError as e:
            message = _describe_network_error(e, port, timeout)
            if attempt < MAX_ATTEMPTS and deadline - time.monotonic() > RETRY_DELAY_SECONDS:
                logger.warning(f"{message} (attempt {attempt}/{MAX_ATTEMPTS}), "
                               f"retrying in {RETRY_DELAY_SECONDS} s")
                # Logging takes time too - check again.
                if deadline - time.monotonic() > RETRY_DELAY_SECONDS:
                    time.sleep(RETRY_DELAY_SECONDS)
                    continue
            logger.error(f"{message} - giving up after {attempt} attempt(s)")
            raise AmmeterError(f"{message} (after {attempt} attempt(s))") from e


def request_current_from_ammeter(port: int, command: bytes,
                                 timeout: float = DEFAULT_TIMEOUT_SECONDS) -> float:
    """
    Return the current (A) measured by the ammeter on `port`.

    timeout: total time budget for the whole request, including retries.
    Network errors are retried (up to MAX_ATTEMPTS) while the budget allows;
    bad data is not.

    Raises:
        ValueError: invalid timeout.
        AmmeterError: no complete reply in time, or an empty, corrupted,
            non-numeric or non-finite reply.

    Best effort, not real-time: a step may overrun slightly; the 'localhost'
    lookup and the reply checks are not timed.
    """
    # Check the setting before any network step.
    timeout = validate_timeout(timeout)

    # 1. Read the reply (one time budget, with retry).
    data = _read_reply_with_retry(port, command, timeout)

    # 2. Empty reply.
    if not data:
        logger.error(f"Port {port}: empty response for command {command!r}")
        raise AmmeterError(f"Empty response from ammeter on port {port}")

    # 3. Corrupted bytes (not valid text).
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError as e:
        logger.error(f"Port {port}: corrupted response {data!r}")
        raise AmmeterError(f"Corrupted response from ammeter on port {port}") from e

    # 4. Text that is not a number.
    try:
        measured_value = float(text)
    except ValueError as e:
        logger.error(f"Port {port}: response is not a number: {text!r}")
        raise AmmeterError(f"Invalid value from ammeter on port {port}: {text!r}") from e

    # 5. Reject inf and nan (float() accepts them).
    if not math.isfinite(measured_value):
        logger.error(f"Port {port}: response is not a finite number: {text!r}")
        raise AmmeterError(f"Non-finite value from ammeter on port {port}: {text!r}")

    # 6. Success.
    logger.debug(f"Port {port}: received current measurement {measured_value} A")
    return measured_value
