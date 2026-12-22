"""What the Jev requests of one run cost, summed across the threads the run uses."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class Spend:
    """A running total in USD."""

    def __init__(self) -> None:
        self.usd = 0.0
        self._lock = threading.Lock()

    def add(self, usd: float) -> None:
        with self._lock:
            self.usd += usd


_current: ContextVar[Spend | None] = ContextVar("jev_spend", default=None)


@contextmanager
def metered(spend: Spend | None = None) -> Iterator[Spend]:
    """Collects what the block's Jev requests cost, into `spend` when given."""
    total = spend or Spend()
    token = _current.set(total)
    try:
        yield total
    finally:
        _current.reset(token)


def record(usd: float) -> None:
    """Adds `usd` to the run being metered, if one is."""
    total = _current.get()
    if total is not None:
        total.add(usd)


def carried[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    """`fn` for a worker thread, its spend counted in the caller's run."""
    total = _current.get()
    if total is None:
        return fn

    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        with metered(total):
            return fn(*args, **kwargs)

    return run
