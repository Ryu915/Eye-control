"""Tilting your head to a shoulder goes back or forward.

It presses the active app's own Back or Forward menu item. A keyboard shortcut
would be simpler, but Cmd+[ also changes the text in code editors.
"""
import math
from collections import deque

import ApplicationServices as AX

TILT_DEGREES = 9     # calibration showed ordinary movement staying under about 6
STARTED_DEGREES = 7  # from here on, the boxes hold still
HOLD_SECONDS = 0.15
MOSTLY = 1.0         # the head must tilt more than it turns; pushing your chin left also tilts it
TURN_SECONDS = 1.0   # how far back to look for the turn
REST_SECONDS = 4.0   # the resting tilt follows slow changes over this time
POSTURE_SECONDS = 3  # a tilt held longer is just a new way of sitting
NAMES = {-1: {"back", "go back"}, 1: {"forward", "go forward"}}


class Tilt:
    """Reports -1 (left, back) or 1 (right, forward) once for each tilt."""

    def __init__(self):
        self.active = False
        self._rest = self._time = self._since = self._held = None
        self._done = False
        self._heads = deque()  # recent (time, (right, down))

    def _turned(self, head, now):
        """How many degrees the head turned or nodded lately."""
        self._heads.append((now, head))
        while now - self._heads[0][0] > TURN_SECONDS:
            self._heads.popleft()
        return max(math.dist(head, before) for _, before in self._heads)

    def update(self, angle, now, head=(0, 0)):
        """angle is in degrees, positive towards your right shoulder. head is (right, down)."""
        turned = self._turned(head, now)
        if self._rest is None:
            self._rest, self._time = angle, now
        dt, self._time = now - self._time, now
        offset = angle - self._rest
        if abs(offset) > STARTED_DEGREES and not self._done and abs(offset) < MOSTLY * turned:
            self.active, self._since, self._held = False, None, None  # a push or a look, not a tilt
            return 0
        self.active = abs(offset) > STARTED_DEGREES
        if not self.active:
            self._rest += min(dt / REST_SECONDS, 1) * offset
            self._since = self._held = None
            self._done = False
            return 0
        if self._since is None:
            self._since = now
        if now - self._since > POSTURE_SECONDS:
            self._rest = angle
            return 0
        if abs(offset) < TILT_DEGREES:
            self._held = None
            return 0
        if self._held is None:
            self._held = now
        if self._done or now - self._held < HOLD_SECONDS:
            return 0
        self._done = True
        return 1 if offset > 0 else -1


def attribute(element, name):
    error, value = AX.AXUIElementCopyAttributeValue(element, name, None)
    return None if error else value


def navigate(way, pid, get=attribute, press=lambda item: AX.AXUIElementPerformAction(item, "AXPress") == 0):
    """Press Back (-1) or Forward (1) in an app's menus. Returns success."""
    app = AX.AXUIElementCreateApplication(pid)
    AX.AXUIElementSetMessagingTimeout(app, 0.3)
    bar = get(app, "AXMenuBar")
    for top in (get(bar, "AXChildren") or [])[1:] if bar else []:  # the first is the Apple menu
        for menu in get(top, "AXChildren") or []:
            for item in get(menu, "AXChildren") or []:
                title = (get(item, "AXTitle") or "").strip("\u200e\u200f ").lower()
                if title in NAMES[way]:
                    # Apps can be late to update this, so press either way. macOS
                    # ignores it, but reports success, if there's nowhere to go.
                    ready = bool(get(item, "AXEnabled"))
                    return press(item) and ready
    return False
