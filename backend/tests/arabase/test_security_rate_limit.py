"""Requests sent at the same time must not get past a rate limit together."""

import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from jadawel.throttling.exceptions import RateLimitExceededException
from jadawel.throttling.handler import rate_limit
from jadawel.throttling.types import RateLimit

# The conftest looks at the database settings before every test.
pytestmark = pytest.mark.django_db


def test_parallel_calls_cannot_exceed_the_rate_limit():
    callers = 6
    calls, denied = [], []
    # Every caller is held back between reading the clock and being counted.
    barrier = threading.Barrier(callers)

    def wait_and_read_clock():
        barrier.wait(timeout=10)
        return time.time()

    def func():
        calls.append(1)

    limited = rate_limit(rate=RateLimit.from_string("2/m"), key=str(uuid4()))(func)

    def call():
        try:
            limited()
        except RateLimitExceededException:
            denied.append(1)

    clock = SimpleNamespace(time=wait_and_read_clock)
    with patch("jadawel.throttling.handler.time", clock):
        threads = [threading.Thread(target=call) for _ in range(callers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)

    assert (len(calls), len(denied)) == (2, 4)


def test_denied_calls_do_not_extend_the_rate_limit():
    limited = rate_limit(
        rate=RateLimit.from_string("1/m"), key=str(uuid4()), raise_exception=False
    )(lambda: "done")
    start = time.time()
    results = []
    for seconds in (0, 30, 59, 61, 62):
        clock = SimpleNamespace(time=lambda: start + seconds)
        with patch("jadawel.throttling.handler.time", clock):
            results.append(limited())
    assert results == ["done", None, None, "done", None]
