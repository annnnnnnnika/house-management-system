"""Liveness of the background loop, independent of external service readiness."""

from pathlib import Path
from time import monotonic, time

MARKER = Path("/tmp/hms-progress")
_next_write = 0.0


def pulse() -> None:
    global _next_write
    now = monotonic()
    if now >= _next_write:
        MARKER.touch()
        _next_write = now + 5


def healthy() -> bool:
    try:
        return 0 <= time() - MARKER.stat().st_mtime < 75
    except FileNotFoundError:
        return False
