"""Finds clickable things in part of the screen, using the macOS Accessibility API.

Positions are in screen points, with (0, 0) at the top left of the main display.
"""
import math
import time
from dataclasses import dataclass, replace

import ApplicationServices as AX
import Quartz

SPACING = 16  # gap between the spots we check, the size of a small icon
QUICK_SPACING = 32  # a first look, four times as fast, that can miss small icons
CACHE_SECONDS = 0.5

CLICKABLE = {
    "AXButton", "AXLink", "AXMenuItem", "AXMenuBarItem", "AXCheckBox", "AXRadioButton",
    "AXPopUpButton", "AXMenuButton", "AXTextField", "AXTextArea", "AXComboBox",
    "AXDisclosureTriangle", "AXDockItem", "AXSlider", "AXIncrementor", "AXRow",
}
# These are only sometimes clickable, so we also check that they can be pressed.
MAYBE_CLICKABLE = {"AXGroup", "AXImage", "AXStaticText", "AXCell"}
ROW_PARTS = {"AXCell", "AXTextField", "AXStaticText", "AXImage"}
PRESS_ACTIONS = {"AXPress", "AXOpen"}
BROWSERS = {
    "com.google.Chrome", "com.brave.Browser", "com.microsoft.edgemac", "company.thebrowser.Browser",
}
LABELS = ["AXTitle", "AXDescription", "AXValue"]
DETAILS = ["AXRole", "AXPosition", "AXSize", "AXEnabled", "AXParent"]


@dataclass(frozen=True)
class Target:
    element: object
    role: str
    x: float
    y: float
    width: float
    height: float
    opens: bool = False  # needs a double click, like a file in Finder

    @property
    def center(self):
        return self.x + self.width / 2, self.y + self.height / 2

    def contains(self, x, y):
        return self.x <= x <= self.x + self.width and self.y <= y <= self.y + self.height

    def distance(self, x, y):
        """Distance to the nearest edge; 0 when inside."""
        dx = max(self.x - x, 0, x - self.x - self.width)
        dy = max(self.y - y, 0, y - self.y - self.height)
        return math.hypot(dx, dy)

    def score(self, x, y):
        """Lower is better. Also prefers centers, so a small button beside
        your gaze can beat a big area around it."""
        center = math.dist(self.center, (x, y))
        return self.distance(x, y) + 0.3 * min(center, 200)


def spots(area, spacing=SPACING):
    """Evenly spaced points covering an area."""
    columns = range(math.ceil(area.width / spacing))
    rows = range(math.ceil(area.height / spacing))
    return [
        (area.x + (column + 0.5) * spacing, area.y + (row + 0.5) * spacing)
        for row in rows for column in columns
    ]


def visible_part(target, seen, area, spacing=SPACING):
    """Trim the parts of a target hidden behind another window or scrolled away.

    seen is the box of spots where it showed up. If spots further out, still in
    the looked-up area, didn't show it, it must be covered there.
    """
    left, top, right, bottom = target.x, target.y, target.x + target.width, target.y + target.height
    if seen[0] - spacing > area.x:
        left = max(left, seen[0] - spacing)
    if seen[1] - spacing > area.y:
        top = max(top, seen[1] - spacing)
    if seen[2] + spacing < area.x + area.width:
        right = min(right, seen[2] + spacing)
    if seen[3] + spacing < area.y + area.height:
        bottom = min(bottom, seen[3] + spacing)
    return replace(target, x=left, y=top, width=right - left, height=bottom - top)


def front_window(windows, app, screen):
    """The visible part of the window you're working in, as (x, y, width, height).

    windows lists what's on screen, front to back, and app is the active app's
    process id. If that app has nothing on screen, the frontmost window counts.
    """
    other = None
    for window in windows:
        if window["kCGWindowLayer"] != 0 or window.get("kCGWindowAlpha", 1) == 0:
            continue  # menus, the Dock and other extras
        bounds = window["kCGWindowBounds"]
        left, top = max(bounds["X"], 0), max(bounds["Y"], 0)
        right = min(bounds["X"] + bounds["Width"], screen[0])
        bottom = min(bounds["Y"] + bounds["Height"], screen[1])
        if right - left < 100 or bottom - top < 100:
            continue
        box = (left, top, right - left, bottom - top)
        if window["kCGWindowOwnerPID"] == app:
            return box
        other = other or box
    return other


def windows_on_screen():
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    return Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []


class TargetFinder:
    def __init__(self, screen_width, screen_height):
        self._size = (screen_width, screen_height)
        self._system = AX.AXUIElementCreateSystemWide()
        # Don't let one frozen app hold everything up.
        AX.AXUIElementSetMessagingTimeout(self._system, 0.1)
        self._cache = {}
        self._asked = {}  # apps we asked to share their contents

    def find(self, area, spacing=SPACING, wanted=lambda: True):
        """Return the clickable things in an area, or None if it stopped being wanted."""
        now = time.monotonic()
        self._cache = {k: v for k, v in self._cache.items() if now - v[0] < CACHE_SECONDS}
        # Every spot is checked, even inside something already found: a window
        # behind can reach underneath the one you're looking at.
        found, seen = {}, {}
        for x, y in spots(area, spacing):
            if not wanted():
                return None
            if not (0 <= x < self._size[0] and 0 <= y < self._size[1]):
                continue
            target = self._at(x, y, now)
            if target is not None:
                known = found.get(target.element)
                if known is None or target.opens:  # any openable part will do
                    found[target.element] = target
                left, top, right, bottom = seen.get(target.element, (x, y, x, y))
                seen[target.element] = min(left, x), min(top, y), max(right, x), max(bottom, y)
        parts = [visible_part(target, seen[key], area, spacing) for key, target in found.items()]
        return [part for part in parts if part.width >= 4 and part.height >= 4]

    def at(self, x, y):
        """Return the clickable thing exactly at a position, or None."""
        self._cache = {}
        return self._at(x, y, time.monotonic())

    def label(self, element):
        """An element's text, to recognize it again. Never saved."""
        error, values = AX.AXUIElementCopyMultipleAttributeValues(element, LABELS, 0, None)
        return None if error or not values else tuple(v for v in values if isinstance(v, str) and v) or None

    def open_up(self, app):
        """Ask an app to share its contents. Browsers and apps like VS Code
        hide them until something that uses Accessibility asks."""
        pid = app.processIdentifier()
        if pid in self._asked:
            return
        self._asked[pid] = None
        name = "AXEnhancedUserInterface" if app.bundleIdentifier() in BROWSERS else "AXManualAccessibility"
        element = AX.AXUIElementCreateApplication(pid)
        AX.AXUIElementSetMessagingTimeout(element, 0.3)
        error, on = AX.AXUIElementCopyAttributeValue(element, name, None)
        if not on and AX.AXUIElementSetAttributeValue(element, name, True) == 0:
            self._asked[pid] = (element, name)

    def another(self):
        """One for use in another thread, that still puts back the same app settings."""
        finder = TargetFinder(*self._size)
        finder._asked = self._asked
        return finder

    def close_up(self):
        """Put back the app settings we changed."""
        for change in self._asked.values():
            if change:
                AX.AXUIElementSetAttributeValue(*change, False)

    def _at(self, x, y, now):
        error, element = AX.AXUIElementCopyElementAtPosition(self._system, x, y, None)
        if error or element is None:
            return None
        # What's under a point is often a label inside the button, so walk up.
        found = None
        for _ in range(5):
            if element is None:
                break
            if element not in self._cache:
                self._cache[element] = (now, *self._inspect(element))
            _, target, parent = self._cache[element]
            if target is not None:
                if target.role not in ROW_PARTS:
                    # A file's name and icon belong to its row: one file, one target.
                    if found is None:
                        return target
                    return replace(target, opens=found.opens) if target.role == "AXRow" else found
                # Finder marks only some parts of a file as openable.
                found = replace(found or target, opens=target.opens or bool(found and found.opens))
            element = parent
        return found

    def _inspect(self, element):
        """Return (target or None, parent)."""
        error, values = AX.AXUIElementCopyMultipleAttributeValues(element, DETAILS, 0, None)
        if error or values is None:
            return None, None
        role, position, size, enabled, parent = values
        if role in ("AXWindow", "AXApplication", "AXWebArea"):
            return None, None
        # A missing value comes back as an error object instead.
        parent = parent if isinstance(parent, AX.AXUIElementRef) else None
        if enabled is False or role not in CLICKABLE | MAYBE_CLICKABLE:
            return None, parent
        error, names = AX.AXUIElementCopyActionNames(element, None)
        actions = set() if error else set(names or ())
        if role in MAYBE_CLICKABLE and not actions & PRESS_ACTIONS:
            return None, parent
        ok_position, point = AX.AXValueGetValue(position, AX.kAXValueCGPointType, None)
        ok_size, extent = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
        if not ok_position or not ok_size or extent.width < 4 or extent.height < 4:
            return None, parent
        if extent.width * extent.height > 0.5 * self._size[0] * self._size[1]:
            return None, parent
        opens = "AXOpen" in actions
        return Target(element, role, point.x, point.y, extent.width, extent.height, opens), parent
