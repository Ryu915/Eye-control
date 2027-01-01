"""Watch-only mode: you work with the mouse and keyboard, the app only looks on.

When you click with the mouse you nearly always look there, so each click shows
where your eyes really were. The rest shows which movements are just you working.

It never learns what you type: macOS only tells it how many keys were pressed.
"""
import threading
import time

import objc
import Quartz
from AppKit import NSWorkspace

from recorder import describe

CHECK_SECONDS = 1 / 60
MOUSE_SECONDS = 1 / 30  # write down where the mouse is this often, while it moves
BUSY_SECONDS = 1.0   # typing and scrolling are written at most this often
COUNTED = {
    "click": Quartz.kCGEventLeftMouseDown, "rightClick": Quartz.kCGEventRightMouseDown,
    "typing": Quartz.kCGEventKeyDown, "scrolling": Quartz.kCGEventScrollWheel,
}


def count(kind):
    return Quartz.CGEventSourceCounterForEventType(Quartz.kCGEventSourceStateHIDSystemState, COUNTED[kind])


def mouse_position():
    point = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return round(point.x), round(point.y)


class Watcher:
    def __init__(self, recorder, component_at, count=count, position=mouse_position):
        self._recorder, self._component_at = recorder, component_at
        self._count, self._position = count, position
        self._counts = {kind: count(kind) for kind in COUNTED}
        self._next = dict.fromkeys(["mouse", "typing", "scrolling"], 0)

    def check(self, now):
        where = self._position()
        for kind in COUNTED:
            total = self._count(kind)
            if total == self._counts[kind]:
                continue
            if kind in self._next:
                if now >= self._next[kind]:
                    self._recorder.write(kind)
                    self._next[kind] = now + BUSY_SECONDS
            else:
                self._clicked(kind, where)
            self._counts[kind] = total
        if now >= self._next["mouse"]:
            self._recorder.change("mouse", list(where))
            self._next["mouse"] = now + MOUSE_SECONDS

    def _clicked(self, kind, where):
        # Written first, so a slow app can't delay the time. The component comes after.
        self._recorder.write("mouseClick", button="right" if kind == "rightClick" else "left", at=list(where))
        threading.Thread(target=self._look_up, args=(where,), daemon=True).start()

    def _look_up(self, where):
        with objc.autorelease_pool():
            self._recorder.write("clicked", at=list(where), on=describe(self._component_at(*where)))


def watch(recorder, finder):
    watcher, next_app = Watcher(recorder, finder.at), 0
    while True:
        with objc.autorelease_pool():
            if time.monotonic() >= next_app:
                app = NSWorkspace.sharedWorkspace().frontmostApplication()
                if app is not None:
                    finder.open_up(app)  # or browsers don't say what you clicked
                next_app = time.monotonic() + 1
            watcher.check(time.monotonic())
        time.sleep(CHECK_SECONDS)
