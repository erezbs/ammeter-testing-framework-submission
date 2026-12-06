"""
Unit tests for the client's total time budget (Ammeters/client.py).

No real network and no real waiting: a FakeClock replaces time.monotonic()
and time.sleep(), and a FakeSocket "takes" a chosen number of seconds per
step. Like a real socket, a step that needs longer than the socket's timeout
advances the clock by the timeout and raises TimeoutError.

Run:  pytest tests/test_client.py -v
"""
import math
from types import SimpleNamespace

import pytest

import Ammeters.client as client
from Ammeters.client import AmmeterError, request_current_from_ammeter

PORT = 5001
COMMAND = b"MEASURE_GREENLEE -get_measurement"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeSocket:
    """A scripted socket.

    connect / send: seconds that step takes.
    replies: list of (seconds, bytes) for each recv() call; b"" means the
             ammeter closed the connection (end of the reply).
    refuse:  connect fails with ConnectionRefusedError after `connect` seconds.
    """

    def __init__(self, clock, connect=0.0, send=0.0, replies=((0.0, b"1.5"), (0.0, b"")),
                 refuse=False):
        self.clock = clock
        self.connect_seconds = connect
        self.send_seconds = send
        self.replies = list(replies)
        self.refuse = refuse
        self.timeout = None
        self.timeouts = []   # every value passed to settimeout(), in order
        self.steps = []      # every blocking step started, in order

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def settimeout(self, seconds):
        self.timeout = seconds
        self.timeouts.append(seconds)

    def _take(self, step, seconds):
        self.steps.append(step)
        if seconds > self.timeout:
            self.clock.now += self.timeout
            raise TimeoutError(f"{step} timed out")
        self.clock.now += seconds

    def connect(self, address):
        self._take("connect", self.connect_seconds)
        if self.refuse:
            raise ConnectionRefusedError("refused")

    def sendall(self, data):
        self._take("send", self.send_seconds)

    def recv(self, size):
        seconds, data = self.replies.pop(0)
        self._take("recv", seconds)
        return data


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=fake.monotonic, sleep=fake.sleep))
    return fake


@pytest.fixture
def network(monkeypatch):
    """Hand out FakeSockets in order: network.queue = [socket for attempt 1, attempt 2, ...]."""
    net = SimpleNamespace(queue=[], created=[])

    def make_socket(*args):
        sock = net.queue.pop(0)
        net.created.append(sock)
        return sock

    monkeypatch.setattr(client, "socket", make_socket)
    return net


# ---------- success ----------

def test_complete_reply_in_several_chunks(clock, network):
    sock = FakeSocket(clock, replies=[(0.1, b"1.2"), (0.1, b"34"), (0.1, b"")])
    network.queue.append(sock)

    assert request_current_from_ammeter(PORT, COMMAND, timeout=5) == 1.234
    assert sock.steps == ["connect", "send", "recv", "recv", "recv"]


def test_every_step_gets_only_the_time_left(clock, network):
    sock = FakeSocket(clock, connect=1.0, send=0.5, replies=[(1.0, b"2.0"), (0.5, b"")])
    network.queue.append(sock)

    request_current_from_ammeter(PORT, COMMAND, timeout=5)

    # connect, send, recv, recv - each timeout is the budget minus the time used so far
    assert sock.timeouts == pytest.approx([5.0, 4.0, 3.5, 2.5])


def test_default_timeout_is_still_5_seconds(clock, network):
    # Backward compatibility: the old two-argument call still works.
    sock = FakeSocket(clock)
    network.queue.append(sock)

    assert request_current_from_ammeter(PORT, COMMAND) == 1.5
    assert sock.timeouts[0] == pytest.approx(client.DEFAULT_TIMEOUT_SECONDS) == 5.0


# ---------- timeouts ----------

def test_timeout_during_connect(clock, network):
    sock = FakeSocket(clock, connect=10)   # needs 10 s, budget is 2 s
    network.queue.append(sock)

    with pytest.raises(AmmeterError, match="timed out") as caught:
        request_current_from_ammeter(PORT, COMMAND, timeout=2)

    assert isinstance(caught.value.__cause__, TimeoutError)   # exception chaining kept
    assert sock.steps == ["connect"]          # nothing sent or read
    assert len(network.created) == 1          # no time left for a retry


def test_timeout_while_receiving(clock, network, monkeypatch):
    errors = []
    monkeypatch.setattr(client.logger, "error", errors.append)
    sock = FakeSocket(clock, replies=[(10, b"1.5")])   # the reply never comes in time
    network.queue.append(sock)

    with pytest.raises(AmmeterError, match="timed out .*: no reply received") as caught:
        request_current_from_ammeter(PORT, COMMAND, timeout=2)

    assert "incomplete" not in str(caught.value)
    assert "no reply received" in errors[0]          # the same message is in the log
    assert len(network.created) == 1


def test_timeout_after_partial_reply_discards_the_part(clock, network, monkeypatch):
    # "1.2" arrives, then the rest ("34") is too late: 1.2 must NOT be returned.
    errors = []
    monkeypatch.setattr(client.logger, "error", errors.append)
    sock = FakeSocket(clock, replies=[(0.5, b"1.2"), (10, b"34")])
    network.queue.append(sock)

    with pytest.raises(AmmeterError, match="timed out .*: incomplete reply received") as caught:
        request_current_from_ammeter(PORT, COMMAND, timeout=2)

    assert isinstance(caught.value.__cause__, TimeoutError)
    assert "incomplete reply received" in errors[0]  # the same message is in the log
    assert sock.steps == ["connect", "send", "recv", "recv"]   # part of the reply did arrive


def test_timeout_during_send(clock, network):
    sock = FakeSocket(clock, send=10)   # sending needs 10 s, budget is 2 s
    network.queue.append(sock)

    with pytest.raises(AmmeterError, match="timed out") as caught:
        request_current_from_ammeter(PORT, COMMAND, timeout=2)

    assert isinstance(caught.value.__cause__, TimeoutError)
    assert sock.steps == ["connect", "send"]   # no read started
    assert len(network.created) == 1


def test_budget_used_up_before_next_step_starts(clock, network):
    # connect + send use the whole 3 s budget, so recv must never start.
    sock = FakeSocket(clock, connect=1.5, send=1.5)
    network.queue.append(sock)

    with pytest.raises(AmmeterError, match="timed out"):
        request_current_from_ammeter(PORT, COMMAND, timeout=3)

    assert sock.steps == ["connect", "send"]


# ---------- retries share the same budget ----------

def test_retry_succeeds_within_the_budget(clock, network):
    network.queue += [FakeSocket(clock, refuse=True), FakeSocket(clock)]

    assert request_current_from_ammeter(PORT, COMMAND, timeout=5) == 1.5
    assert len(network.created) == 2


def test_retries_stop_when_the_budget_runs_out(clock, network):
    # Each attempt: 0.6 s, then refused. Budget 2 s, wait 0.5 s between attempts.
    # Attempt 1 ends at 0.6 s (1.4 s left > 0.5 -> wait). Attempt 2 ends at 1.7 s
    # (0.3 s left, not enough for the wait) -> give up after 2, although 3 are allowed.
    network.queue += [FakeSocket(clock, connect=0.6, refuse=True) for _ in range(3)]

    with pytest.raises(AmmeterError, match=r"after 2 attempt\(s\)"):
        request_current_from_ammeter(PORT, COMMAND, timeout=2)

    assert len(network.created) == 2
    assert clock.now - 1000.0 <= 2.0          # the whole call stayed inside the budget


def test_gives_up_after_exactly_3_tries_when_time_remains(clock, network):
    # The attempt limit, not the time budget, must stop the retries here:
    # every connection is refused at once, and the 5 s budget is never used up.
    network.queue += [FakeSocket(clock, refuse=True) for _ in range(4)]   # a 4th would be a bug

    with pytest.raises(AmmeterError, match=r"Cannot connect .* \(after 3 attempt\(s\)\)"):
        request_current_from_ammeter(PORT, COMMAND, timeout=5)

    assert len(network.created) == 3                     # exactly 3 tries, no 4th
    assert clock.now - 1000.0 == pytest.approx(1.0)      # 2 waits of 0.5 s - most of the budget is left


def test_budget_is_checked_again_right_before_sleeping(clock, network, monkeypatch):
    # Attempt 1 is refused at once: 2 s left, enough for the 0.5 s wait.
    # But writing the warning takes 1.8 s, leaving only 0.2 s, so the client
    # must give up instead of sleeping past the deadline.
    def slow_warning(message):
        clock.now += 1.8

    monkeypatch.setattr(client.logger, "warning", slow_warning)
    network.queue += [FakeSocket(clock, refuse=True), FakeSocket(clock)]

    with pytest.raises(AmmeterError, match=r"after 1 attempt\(s\)"):
        request_current_from_ammeter(PORT, COMMAND, timeout=2)

    assert len(network.created) == 1
    assert clock.now == pytest.approx(1001.8)  # no 0.5 s sleep was added


# ---------- bad data is rejected and not retried ----------

@pytest.mark.parametrize("reply, error", [
    (b"", "Empty response"),
    (b"\xff\xfe", "Corrupted response"),
    (b"abc", "Invalid value"),
    (b"nan", "Non-finite value"),
    (b"inf", "Non-finite value"),
], ids=["empty", "invalid_utf8", "not_a_number", "nan", "inf"])
def test_bad_reply_is_rejected_and_not_retried(clock, network, reply, error):
    replies = [(0.0, reply), (0.0, b"")] if reply else [(0.0, b"")]
    network.queue.append(FakeSocket(clock, replies=replies))

    with pytest.raises(AmmeterError, match=error):
        request_current_from_ammeter(PORT, COMMAND, timeout=5)

    assert len(network.created) == 1


# ---------- an invalid timeout is rejected before any network step ----------

@pytest.mark.parametrize("bad_timeout", [0, -1, math.inf, math.nan, True, "5", None],
                         ids=["zero", "negative", "inf", "nan", "bool", "text", "none"])
def test_invalid_timeout_is_rejected(clock, network, bad_timeout):
    with pytest.raises(ValueError, match="timeout must be a positive, finite number"):
        request_current_from_ammeter(PORT, COMMAND, timeout=bad_timeout)

    assert network.created == []              # no connection was even tried
