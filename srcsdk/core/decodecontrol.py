"""Opt-in cooperative cancellation for nested, read-only media decoders.

No state crosses threads. Existing decoder callers run unchanged; an interactive
caller supplies a predicate while decoding, and safe loop boundaries poll it.
"""
from contextlib import contextmanager
import threading

_state = threading.local()


class DecodeCancelled(Exception):
    """A decoded result is no longer wanted; partial samples are discarded."""


def poll():
    check = getattr(_state, "check", None)
    if check is not None and not check():
        raise DecodeCancelled("Media decoding canceled.")


@contextmanager
def cancellable(check=None):
    previous = getattr(_state, "check", None)
    _state.check = check
    try:
        poll()
        yield
        poll()
    finally:
        _state.check = previous
