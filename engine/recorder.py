"""Keeps a diary of each highlighting session, to see what felt wrong afterwards.

One line per event, in data/sessions/. It holds only numbers, kinds of components
(like AXButton) and the active app's name: no pictures, and no text from the screen.
Everything stays on this Mac. Read it with: uv run python report.py
"""
import json
import threading
import time
from datetime import datetime
from pathlib import Path

SESSIONS = Path(__file__).parent / "data" / "sessions"
WATCHED = SESSIONS.parent / "watched"  # from watch-only mode, kept apart so neither pushes the other out
KEEP = 10  # older sessions are deleted; an hour takes roughly 40 MB


def describe(target):
    """[kind, x, y, width, height], or None. Never the component's text."""
    return target and [target.role, *(round(n) for n in (target.x, target.y, target.width, target.height))]


class Recorder:
    def __init__(self, folder=SESSIONS, clock=time.monotonic):
        folder.mkdir(parents=True, exist_ok=True)
        for old in sorted(folder.glob("*.jsonl"))[:1 - KEEP]:
            old.unlink()
        self.path = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.jsonl"
        self._file = self.path.open("a", buffering=1)  # each line is saved at once
        self._clock, self._start = clock, clock()
        self._lock = threading.Lock()
        self._last = {}

    def write(self, kind, **values):
        """A full disk or similar must never stop the app itself."""
        line = json.dumps({"t": round(self._clock() - self._start, 3), "kind": kind, **values})
        with self._lock:
            try:
                self._file.write(line + "\n")
            except OSError:
                pass

    def change(self, kind, value):
        """Write only when the value differs from last time."""
        if kind not in self._last or self._last[kind] != value:
            self._last[kind] = value
            self.write(kind, value=value)


class NoRecorder:
    def write(self, kind, **values):
        pass

    def change(self, kind, value):
        pass
