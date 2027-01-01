"""The enlarged view: rest your eyes somewhere and that part of the screen opens bigger.

The gaze dot is off by some centimeters, however big things are. So when they're
drawn bigger, it's much more often on the right one. You choose in the view, and the
click goes to the real thing behind it.

The picture of the screen stays in memory while the view is open. It's never saved.
"""
import math
from collections import deque
from dataclasses import replace
from statistics import median

import Quartz

from graph import BIG, Graph, chances
from picker import REACT_SECONDS, RELEASE_POINTS, RELEASE_SECONDS, Area
from targets import Target

WIDTH, HEIGHT = 500, 320  # the part of the screen it shows
SCALE = 2.5               # leaves an edge of the screen free all around
REST_SECONDS = 1.2        # shorter opens it all the time while you just read
READY_SECONDS = 0.6       # start looking up what's there, so it opens without a wait
REST_POINTS = 150         # your gaze counts as resting within this; in real use the dot wanders this much
AWAY_POINTS = 200         # after closing, look this far away before it opens again...
AGAIN_SECONDS = 3.0       # ...or, after a click, just wait this long
FEWEST = 2                # things to choose from; otherwise there's no point
LOOKS_SECONDS = 0.6
OUTSIDE_POINTS, OUTSIDE_SECONDS = 60, 1.0  # looking past the view this long closes it
IDLE_SECONDS = 15.0       # so does doing nothing in it


class Rest:
    """Notices when your eyes rest somewhere, and says when to open the view."""

    def __init__(self, screen):
        self._screen = screen
        self.area = None  # the part of the screen to enlarge, once you've begun to rest
        self._looks = deque()
        self._closed_at = self._again_at = None

    def closed(self, gaze, now, clicked):
        """The view just closed. After a click you may want something right there again."""
        self.reset()
        self._closed_at, self._again_at = gaze, now + AGAIN_SECONDS if clicked else math.inf

    def reset(self):
        self.area = None
        self._looks.clear()

    def update(self, gaze, now):
        """Returns True once your eyes have rested long enough."""
        if self._closed_at is not None:
            if math.dist(gaze, self._closed_at) < AWAY_POINTS and now < self._again_at:
                self.reset()
                return False
            self._closed_at = None
        self._looks.append((now, gaze))
        while now - self._looks[0][0] > REST_SECONDS + 0.1:
            self._looks.popleft()
        middle = tuple(median(look[i] for _, look in self._looks) for i in (0, 1))
        if max(math.dist(middle, look) for _, look in self._looks) > REST_POINTS:
            self.area = None
            while math.dist(self._looks[0][1], gaze) > REST_POINTS:
                self._looks.popleft()
            return False
        rested = now - self._looks[0][0]
        if self.area is None and rested >= READY_SECONDS:
            self.area = Area.around(*middle, WIDTH, HEIGHT, self._screen)
        return self.area is not None and rested >= REST_SECONDS


class View:
    """The open view. Everything in it is in screen points, as drawn."""

    def __init__(self, source, targets, gaze, now, screen, chin, picture=None):
        self.source, self.picture = source, picture
        self.area = Area.around(*source.center, source.width * SCALE, source.height * SCALE, screen)
        self.choice, self.step, self.likely = None, None, []
        self._real = {}
        self.graph = Graph(BIG * SCALE**2)
        self._fill(targets)
        self._chin = chin
        chin.settle(now)
        self._looks, self._choices = deque(), deque()
        self._by_chin = None  # (time, gaze) of the last push, while the chin has the last word
        self._misses = 0  # lookups in a row that found something else
        self._used = now  # when you last did something
        self._outside = None  # since when you've looked past it
        self._opened = now

    def _fill(self, targets):
        self._real = {}
        self.graph.update([shown for shown in map(self._enlarge, targets) if shown])

    def refresh(self, targets):
        """Take over a newer lookup. Apps like WhatsApp keep replacing their buttons with
        new copies, and a click on an old one does nothing. Returns False if something
        else is there now, so the view should close."""
        old, real = self.graph.nodes, self._real
        self._fill(targets)
        now = {node.element: self._twin(node) for node in old}
        if sum(twin is not None for twin in now.values()) < 0.5 * len(old):
            self._real = real
            self.graph.update(old)
            self._misses += 1
            return self._misses < 2  # one bad lookup happens while an app redraws itself
        self._misses = 0
        if self.choice:
            self.choice = now.get(self.choice.element) or self._twin(self.choice)
        self._choices = deque(
            (time, choice and (now.get(choice.element) or self._twin(choice))) for time, choice in self._choices
        )
        return True

    def _twin(self, node):
        """The same thing in the newest lookup: itself, or a new copy in its place."""
        def moved(other):
            return max(abs(node.x - other.x), abs(node.y - other.y),
                       abs(node.width - other.width), abs(node.height - other.height))
        same = self.graph.find(node.element)
        if same is not None and moved(same) < 8 * SCALE:
            return same
        return next((other for other in self.graph.nodes if other.role == node.role and moved(other) < 4 * SCALE), None)

    def _enlarge(self, target):
        """The target as drawn in the view, or None if too little of it is there."""
        left, top = max(target.x, self.source.x), max(target.y, self.source.y)
        width = min(target.x + target.width, self.source.x + self.source.width) - left
        height = min(target.y + target.height, self.source.y + self.source.height) - top
        if width < 4 or height < 4:
            return None
        inside = width * height / (target.width * target.height)
        if inside < 0.4 and width * height < 0.1 * WIDTH * HEIGHT:
            return None  # just a corner of something
        self._real[target.element] = target
        x, y = self.enlarge(left, top)
        return replace(target, x=x, y=y, width=width * SCALE, height=height * SCALE)

    def enlarge(self, x, y):
        return self.area.x + (x - self.source.x) * SCALE, self.area.y + (y - self.source.y) * SCALE

    def back(self, x, y):
        """From a place in the view to the real place on the screen."""
        return self.source.x + (x - self.area.x) / SCALE, self.source.y + (y - self.area.y) / SCALE

    def real(self, shown):
        return shown and self._real.get(shown.element)

    @property
    def worth_opening(self):
        whole = WIDTH * HEIGHT * SCALE**2
        return sum(node.width * node.height < 0.5 * whole for node in self.graph.nodes) >= FEWEST

    def pick(self, gaze, head, now):
        """Update the choice from your eyes, or from a chin push."""
        self.likely = []
        self._looks.append((now, gaze))
        while now - self._looks[0][0] > LOOKS_SECONDS:
            self._looks.popleft()
        was_pushing = self._chin.pushing
        self.step = self._chin.update(*head, now)
        if self._chin.pushing and not was_pushing:
            self.choice = self.recall(now)
        if self.step and self.choice:
            self._used = now
            self._by_chin = now, gaze
            self.choice = self.graph.connection(self.choice, self.step) or self.choice
        elif not self.graph.nodes:
            self.choice = None
        elif self.choice and (self._chin.pushing or self._chin.starting):
            if self._by_chin:
                self._by_chin = now, gaze
        elif not self._chin_decides(gaze, now):
            scores = self.graph.scores(self._looks, now)
            new = self.graph.choose(scores, self.choice, now)
            if self.choice is None or new.element != self.choice.element:
                self.likely = chances(scores)
            self.choice = new
        self._choices.append((now, self.choice))
        while now - self._choices[0][0] > 2 * REACT_SECONDS:
            self._choices.popleft()
        return self.choice

    def _chin_decides(self, gaze, now):
        if self._by_chin is None:
            return False
        pushed_at, looked_at = self._by_chin
        if now - pushed_at < RELEASE_SECONDS or math.dist(gaze, looked_at) < RELEASE_POINTS:
            return True
        self._by_chin = None
        return False

    def recall(self, now):
        """The choice from just before a push or squint disturbed your gaze."""
        if self._by_chin or not self._choices:
            return self.choice
        earlier = [choice for time, choice in self._choices if time <= now - REACT_SECONDS]
        return earlier[-1] if earlier else self._choices[0][1]

    def settle(self, now):
        self._chin.settle(now)

    def finished(self, gaze, now):
        """Why the view should close by itself, or None."""
        if self.area.distance(*gaze) <= OUTSIDE_POINTS:
            self._outside = None
        elif self._outside is None:
            self._outside = now
        if self._outside is not None and now - self._outside > OUTSIDE_SECONDS:
            return "looked away"
        return "nothing happened" if now - self._used > IDLE_SECONDS else None

    def drawing(self):
        return self.graph.picture(self.graph.nodes, self.choice)


def take_picture(area, below):
    """A picture of part of the screen, without our own drawings. None if macOS doesn't allow it."""
    if not Quartz.CGPreflightScreenCaptureAccess():
        return None
    return Quartz.CGWindowListCreateImage(
        ((area.x, area.y), (area.width, area.height)),
        Quartz.kCGWindowListOptionOnScreenBelowWindow, below, Quartz.kCGWindowImageDefault,
    )
