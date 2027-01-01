"""Scrolling: look at the bottom of the screen and hold your mouth open to go
down. The same at the top goes back up. Close your mouth to stop.

Your mouth is used for nothing else, so this can't be mistaken for choosing
something, and your head can stay still.
"""
import threading
import time
from collections import deque
from statistics import median

import Quartz

BOTTOM_ZONE = 0.25    # part of the screen height that counts as the bottom...
TOP_ZONE = 0.19       # ...and the top, smaller because more things to choose are up there
LOOK_SECONDS = 1.0    # your usual gaze over this long decides

OPEN = 0.2            # MediaPipe's jawOpen score, from 0 to 1, that counts as open...
CLOSED = 0.12         # ...and as closed again. The user's own openings are about 0.2 to 0.6
HOLD_SECONDS = 0.5    # longer than most openings while talking
SLOW, FAST = 0.35, 1.1  # window heights per second, at first and later
SPEED_UP_SECONDS = 2.5  # how long it takes to get to full speed


class ScrollGesture:
    """Combines where you look with your mouth. Directions: 1 is down, -1 is up."""

    def __init__(self, screen_height):
        self.zone = 0       # the direction an open mouth would scroll now
        self.direction = 0  # the direction it is scrolling
        self.waiting = False  # open at the top or bottom, but not for long enough yet
        self._height = screen_height
        self._looks = deque()
        self._open = False
        self._opened = None   # when
        self._wanted = 0      # where you looked as your mouth opened
        self._started = self._time = None

    def cancel(self):
        """Stop, and wait for the mouth to close before starting again."""
        self.direction, self.waiting, self._wanted = 0, False, 0
        self._looks.clear()

    def update(self, gaze_y, mouth, now):
        """Returns how much to scroll, in window heights; negative is up."""
        dt = min(now - self._time, 0.1) if self._time is not None else 0
        self._time = now
        was_open = self._open
        self._open = mouth > (CLOSED if was_open else OPEN)
        if not self._open:
            self.direction, self.waiting = 0, False
            self._look(gaze_y, now)
            return 0
        if not was_open:
            # Decided now, as opening your mouth can disturb the gaze.
            self._opened, self._wanted = now, self.zone
        if self._wanted == 0:
            self._look(gaze_y, now)
            return 0
        if self.direction == 0:
            self.waiting = now - self._opened < HOLD_SECONDS
            if self.waiting:
                return 0
            self.direction, self._started = self._wanted, now
        speed = SLOW + (FAST - SLOW) * min((now - self._started) / SPEED_UP_SECONDS, 1)
        return speed * dt * self.direction

    def _look(self, gaze_y, now):
        self._looks.append((now, gaze_y))
        while now - self._looks[0][0] > LOOK_SECONDS:
            self._looks.popleft()
        usual = median(y for _, y in self._looks) / self._height
        self.zone = 1 if usual > 1 - BOTTOM_ZONE else -1 if usual < TOP_ZONE else 0


def post_scroll(pixels):
    """Positive scrolls down the page."""
    event = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitPixel, 1, -pixels)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def post_move(x, y):
    event = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x, y), Quartz.kCGMouseButtonLeft)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


class Scroller:
    """Spreads each scroll over a moment, so the page glides."""

    def __init__(self, post=post_scroll, move=post_move):
        self._post, self._move = post, move
        self._left = 0
        self._lock = threading.Lock()
        self._wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def scroll(self, amount, window, x):
        """Scroll a window by a share of its height, in the part above or below your gaze."""
        left, top, width, height = window
        with self._lock:
            if self._left == 0:
                # macOS scrolls whatever is under the cursor.
                self._move(min(max(x, left + 30), left + width - 30), top + height / 2)
            self._left += round(amount * height)
        self._wake.set()

    def _run(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            while self._left:
                with self._lock:
                    size = min(abs(self._left), max(4, round(abs(self._left) * 0.15)))
                    step = size if self._left > 0 else -size
                    self._left -= step
                self._post(step)
                time.sleep(1 / 60)
