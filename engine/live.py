"""Live calibration: keeps correcting the gaze dot from your own mouse clicks.

You nearly always look at what you click, so each click shows where the dot should
have been. From recent clicks it learns to shift and stretch the dot's position.
The real calibration is never changed, and the correction is only used while it
beats having none.
"""
import hashlib
import json
from collections import deque
from pathlib import Path

import numpy as np
import Quartz

SAVED = Path(__file__).parent / "data" / "live.json"
LOOK_SECONDS = 0.4  # where you looked this long before a click
FEWEST_LOOKS = 5    # camera frames
FEWEST_CLICKS = 5   # before it corrects anything
KEEP = 200          # clicks
HALF = 30           # a click counts half as much after this many newer ones
CAUTION = 1.0       # higher keeps the correction smaller, most of all with few clicks
ODD = 0.08          # screens; clicks that fit worse than this count for less
JUDGED = 20         # the last clicks that decide whether correcting helps
AGAIN_SECONDS = 0.6   # a double click is one lesson
OWN_CLICK_SECONDS = 1.0  # clicks this soon after a squint are the app's own


class LiveCorrection:
    def __init__(self, model, path=SAVED):
        """model: the calibration it belongs to. A new calibration starts it afresh."""
        self._path = path
        self._id = hashlib.sha256(json.dumps(model.to_dict()).encode()).hexdigest()[:16]
        self._clicks = deque(maxlen=KEEP)  # (where the dot was, where the click was)
        self._scores = deque(maxlen=JUDGED)  # (miss without, miss with), each before learning from it
        self._weights = None
        self._looks = deque()  # recent (time, uncorrected position)
        self._last_click = -AGAIN_SECONDS
        try:
            saved = json.loads(path.read_text())
            if saved["calibration"] == self._id:
                self._clicks.extend((np.array(dot), np.array(click)) for dot, click in saved["clicks"])
                self._scores.extend(map(tuple, saved["scores"]))
                self._learn()
        except (OSError, ValueError, KeyError, TypeError):
            pass  # nothing usable was saved, so start afresh

    @property
    def clicks(self):
        return len(self._clicks)

    @property
    def helping(self):
        if self._weights is None or len(self._scores) < FEWEST_CLICKS:
            return False
        without, corrected = np.median(np.array(self._scores), axis=0)
        return bool(corrected < without)

    def look(self, position, now):
        """Call with the uncorrected position whenever your eyes are open."""
        self._looks.append((now, np.asarray(position)))
        while now - self._looks[0][0] > LOOK_SECONDS:
            self._looks.popleft()

    def click(self, position, now):
        """You clicked with the mouse at position (0 to 1). Returns True if it was a lesson."""
        looks = [look for time, look in self._looks if now - time <= LOOK_SECONDS]
        again, self._last_click = now - self._last_click < AGAIN_SECONDS, now
        if again or len(looks) < FEWEST_LOOKS:
            return False
        # Far off the screen the exact number means little.
        dot, position = np.clip(np.median(looks, axis=0), -0.5, 1.5), np.asarray(position, dtype=float)
        # Judge first and learn after, so it can't mark its own homework.
        self._scores.append(tuple(
            float(np.linalg.norm(np.clip(guess, 0, 1) - position)) for guess in (dot, self._corrected(dot))
        ))
        self._clicks.append((dot, position))
        self._learn()
        self._save()
        return True

    def correct(self, position):
        return self._corrected(position) if self.helping else np.asarray(position)

    def _corrected(self, position):
        return position if self._weights is None else position + self._terms(position)[0] @ self._weights

    @staticmethod
    def _terms(positions):
        positions = np.clip(np.atleast_2d(positions), -0.5, 1.5)
        return np.column_stack([np.ones(len(positions)), positions - 0.5])

    def _learn(self):
        if len(self._clicks) < FEWEST_CLICKS:
            return
        dots, clicks = (np.array(side) for side in zip(*self._clicks))
        terms, needed = self._terms(dots), clicks - dots
        recent = 0.5 ** (np.arange(len(dots))[::-1] / HALF)
        weight = recent
        for _ in range(15):
            a = terms * weight[:, None]
            self._weights = np.linalg.solve(a.T @ terms + CAUTION * np.eye(3), a.T @ needed)
            left = np.linalg.norm(terms @ self._weights - needed, axis=1)
            weight = recent * np.minimum(1, ODD / np.maximum(left, 1e-6))  # odd clicks count for less

    def _save(self):
        try:
            self._path.write_text(json.dumps({
                "calibration": self._id,
                "clicks": [(dot.round(4).tolist(), click.round(4).tolist()) for dot, click in self._clicks],
                "scores": list(self._scores),
            }))
        except OSError:
            pass  # a full disk must never stop the app


class Mouse:
    """Notices your own mouse clicks on the main screen."""

    def __init__(self):
        self._count = self._clicks()

    @staticmethod
    def _clicks():
        return Quartz.CGEventSourceCounterForEventType(
            Quartz.kCGEventSourceStateHIDSystemState, Quartz.kCGEventLeftMouseDown)

    def clicked(self):
        """The position (0 to 1) of a new click, or None."""
        count = self._clicks()
        if count == self._count:
            return None
        self._count = count
        at = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        size = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size
        x, y = at.x / size.width, at.y / size.height
        return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None  # None: on another screen
