"""Two boxes: your eyes move the area, and the choice inside it goes to whatever you
most likely want (see graph.py). Your chin corrects it, and then has the last word.

The area wraps around the components nearest your gaze. It stays put until you
look away from it for a while, so you have time to check the choice. If your head
turns along with your eyes, it follows at once. A head movement while your eyes
stay is a chin push, and moves the choice one step. Pushes are measured from
wherever your head rests for the place you're looking at.
"""
import math
from collections import deque
from statistics import median
from dataclasses import dataclass

from graph import Graph, chances
from targets import Target

AWAY_SECONDS = 0.8    # how long you must look away before the area moves
EMPTY_SECONDS = 0.3   # the same, when nothing is chosen, so there is nothing to decide
AWAY_MARGIN = 40      # your gaze can stray this far outside before it counts as away
FAR_LOOK = 450        # a chin push alone never moved the gaze this much (9 cm)
GLANCE = 250          # this much eye movement (5 cm) is a real look elsewhere, even if your head moves too
GLANCE_SECONDS = 0.6  # when it happens within this long
TURN_DEGREES = 3.0    # a head turn is at least this, in the direction your eyes went...
TURN_GAZE = 200       # ...while they moved this far (4 cm)...
GAZE_PER_DEGREE = 35  # ...or this for each degree, if that's more. When you push your chin, your eyes
                      # turn back the other way to stay on their place, so the gaze moves less
LANDED_SECONDS = 0.3  # your eyes have arrived once they're steady this long
LANDED_POINTS = 150

REACH = 130           # snap to components this close (2.6 cm), your gaze being a little off
SPOT_SIZE = 44        # the box where there's nothing to snap to
SPOT_SLACK = 20       # it ignores gaze movement smaller than this

GROUP_SIZE = 9        # how many components the area tries to hold
MAX_WIDTH, MAX_HEIGHT = 520, 360
MIN_WIDTH, MIN_HEIGHT = 200, 130
FIRST_WIDTH, FIRST_HEIGHT = 320, 220  # shown at once, until we know what's there
PADDING = 10
BIG = 120_000         # square points; larger things (a page of text) don't join a group
SCAN_WIDTH, SCAN_HEIGHT = 640, 460  # looked up around your gaze, to fill the area

STEPS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
USUAL_PUSHES = {name: (6.7 * x, 6.7 * y) for name, (x, y) in STEPS.items()}  # until yours are learned
PUSH_PART = 0.45      # this much of your own push counts as a push...
PUSH_LIMITS = 2.0, 4.0  # ...within these degrees
PUSH_SECONDS = 0.1    # it must last this long, so a twitch does nothing
STROKE_SECONDS = 0.5  # a push gets that far within this long
BACK_PART = 0.35      # it's on the way back after losing this much of it...
BACK_DEGREES = 2.0    # ...and at least this
BACK_SECONDS = 0.2    # the way back has ended when it gets no further for this long
AGAIN_PART = 0.9      # pushing out again by this much of a push, before that, is a new push
OUT_SECONDS = 0.6     # a push is on its way back within this long; otherwise you just turned your head
USUAL_SECONDS = 5.0   # where your head has mostly been this long is its usual place
RETURN_SECONDS = 5.0  # after that, going back to the old position isn't a push either
SETTLE_SECONDS = 0.15 # ignore the chin just after the area moves or you click...
REACT_SECONDS = 0.2   # pushing or squinting disturbs the gaze this long before we notice it
RELEASE_POINTS = 180  # after a chin push, looking this far away (3.6 cm)...
RELEASE_SECONDS = 1.0 # ...with the chin at rest this long lets your eyes choose again
KEEP_SECONDS = 1.0    # keep a choice this long if a lookup briefly misses it


@dataclass(frozen=True)
class Area:
    x: float
    y: float
    width: float
    height: float

    @property
    def center(self):
        return self.x + self.width / 2, self.y + self.height / 2

    def distance(self, x, y):
        dx = max(self.x - x, 0, x - self.x - self.width)
        dy = max(self.y - y, 0, y - self.y - self.height)
        return math.hypot(dx, dy)

    def holds(self, target):
        """True for things mostly inside, or something big that it sits on."""
        if target.width * target.height > BIG:
            return target.contains(*self.center)
        wide = min(self.x + self.width, target.x + target.width) - max(self.x, target.x)
        high = min(self.y + self.height, target.y + target.height) - max(self.y, target.y)
        return wide > 0 and high > 0 and wide * high >= 0.6 * target.width * target.height

    @classmethod
    def around(cls, x, y, width, height, screen):
        """An area centered on a point, moved if needed to stay on screen."""
        return cls(
            min(max(x - width / 2, 0), screen[0] - width),
            min(max(y - height / 2, 0), screen[1] - height), width, height,
        )


def wrap(targets, x, y, screen):
    """Return an area that fully covers the components nearest a point."""
    small = [t for t in targets if t.width * t.height <= BIG]
    box, count = None, 0
    for target in sorted(small, key=lambda t: (t.distance(x, y), t.score(x, y))):
        if box is None and target.distance(x, y) > REACH:
            break  # nothing close enough
        edges = (target.x, target.y, target.x + target.width, target.y + target.height)
        if box is not None:
            edges = (*map(min, box[:2], edges[:2]), *map(max, box[2:], edges[2:]))
            # List rows can be wider than the limit; then only the height counts.
            limit = max(MAX_WIDTH, box[2] - box[0], target.width)
            if edges[2] - edges[0] > limit or edges[3] - edges[1] > MAX_HEIGHT:
                continue
        box, count = edges, count + 1
        if count == GROUP_SIZE:
            break
    if box is None:
        return Area.around(x, y, MIN_WIDTH, MIN_HEIGHT, screen)
    left, top = max(box[0] - PADDING, 0), max(box[1] - PADDING, 0)
    right, bottom = min(box[2] + PADDING, screen[0]), min(box[3] + PADDING, screen[1])
    width, height = max(right - left, MIN_WIDTH), max(bottom - top, MIN_HEIGHT)
    return Area.around((left + right) / 2, (top + bottom) / 2, width, height, screen)


class Chin:
    """Turns head angles into single steps: (1, 0) is right, (0, 1) is down.

    A push is a quick movement out and straight back, and steps as the head comes
    back. When you look around, your head goes somewhere and stays, so that isn't one.
    This needn't know your resting position, which keeps changing."""

    def __init__(self, pushes=None):
        """pushes: how far (right, down) your head goes for each direction."""
        self._pushes = []  # each: step, direction, degrees needed
        for name, (right, down) in (pushes or USUAL_PUSHES).items():
            size = math.hypot(right, down)
            needed = min(max(PUSH_PART * size, PUSH_LIMITS[0]), PUSH_LIMITS[1])
            self._pushes.append((STEPS[name], (right / size, down / size), needed))
        self._path = deque()  # recent (time, (right, down)) that a stroke can start from
        self._usual = deque()  # (time, (right, down)) over a longer time
        self._ready_at = 0
        self._start = None  # when the current movement became big enough
        self._stroke = None  # the step, direction and degrees needed of the current push
        self._from = None  # where that push started
        self._origin = None  # where the first of several pushes in a row started
        self._far = 0  # the furthest it got
        self._near = None  # the closest to the start since, once it's on the way back
        self._pushed_at = self._back_at = 0
        self._home = None  # (position, until): going back there isn't a push

    def settle(self, now, looked=False):
        """Forget the current movement. looked means the head went along with the
        eyes, so coming back isn't the way back from a push."""
        self._home = None if looked or self._stroke is None else (self._origin, now + RETURN_SECONDS)
        self._ready_at = now + SETTLE_SECONDS
        self._stroke = self._start = None
        self._path.clear()

    @property
    def pushing(self):
        """True during a push, and on the way back from it."""
        return self._stroke is not None

    @property
    def starting(self):
        """True while a movement may still turn out to be a push."""
        return self._start is not None

    def update(self, right, down, now):
        """right and down are head angles in degrees. Returns a step or None."""
        here = right, down
        if not self._usual or now - self._usual[-1][0] >= 0.1:
            self._usual.append((now, here))
            while now - self._usual[0][0] > USUAL_SECONDS:
                self._usual.popleft()
        if self._stroke:
            return self._during_push(here, now)
        if now < self._ready_at:
            return None
        self._path.append((now, here))
        while now - self._path[0][0] > STROKE_SECONDS:
            self._path.popleft()
        # How far you've come from any recent place, in whichever of your own directions fits best.
        strength, step, direction, needed, start = max(
            (((here[0] - x) * dx + (here[1] - y) * dy) / needed, step, (dx, dy), needed, (x, y))
            for _, (x, y) in self._path for step, (dx, dy), needed in self._pushes
        )
        if strength < 1:
            if self._start is not None:
                self._path.clear()  # only a twitch, so coming back from it isn't a push either
            self._start = None
            return None
        if self._home:
            home, until = self._home
            if now > until:
                self._home = None
            elif math.dist(here, home) < math.dist(start, home) - 0.5 * math.dist(here, start):
                self._path.clear()
                self._start = None
                return None
        if self._comes_back(start, here, needed):
            self._path.clear()
            self._start = None
            return None
        if self._start is None:
            self._start = now
        if now - self._start < PUSH_SECONDS:
            return None
        self._stroke, self._from, self._start = (step, direction, needed), start, None
        self._origin = start
        self._far, self._near, self._home = strength * needed, None, None
        self._pushed_at = now
        return None

    def _comes_back(self, start, here, needed):
        """True if a stroke only goes back towards where the head usually is."""
        usual = [median(head[i] for _, head in self._usual) for i in (0, 1)]
        size = math.dist(start, here)
        towards = sum((h - s) * (u - s) for h, s, u in zip(here, start, usual)) / size
        return towards > needed / 2 and size - towards < needed

    def _during_push(self, here, now):
        step, (dx, dy), needed = self._stroke
        along = (here[0] - self._from[0]) * dx + (here[1] - self._from[1]) * dy
        if self._near is None:
            self._far = max(self._far, along)
            if along < self._far - max(BACK_PART * self._far, BACK_DEGREES):
                self._near, self._back_at = along, now
                return step
            if now - self._pushed_at > OUT_SECONDS:
                self.settle(now, looked=True)  # it stays there, so you're looking around
            return None
        if along < -needed:  # it went on past the start, so this may be a push the other way
            self._stroke, start = None, self._from
            self._home = self._origin, now + RETURN_SECONDS
            self._path.clear()
            self._path.append((now, start))
            return None
        if along < self._near:
            self._near, self._back_at = along, now
        if along - self._near >= AGAIN_PART * needed:  # pushed again before coming all the way back
            self._from = self._from[0] + self._near * dx, self._from[1] + self._near * dy
            self._far, self._near = along - self._near, None
            self._pushed_at = now
            return None
        if now - self._back_at > BACK_SECONDS:  # it stopped, so this push is over
            self._home = self._origin, now + RETURN_SECONDS
            self._stroke = None
            self._path.clear()
        return None


class Picker:
    def __init__(self, screen_width, screen_height, pushes=None):
        self.area = None
        self.choice = None
        self.step = None  # the chin push noticed just now, if any
        self.spot = None  # follows your eyes where there's nothing to choose
        self.scan = None  # the part of the screen to look up
        self._size = (screen_width, screen_height)
        self._chin = Chin(pushes)
        self._away_since = None
        self.turned = False  # the area moves now because your head turned
        self._gazes = deque()  # recent (time, gaze, head)
        self._turn_seen = -GLANCE_SECONDS
        self._before_push = None  # the (time, gaze, head) just before a push
        self._waiting = False  # for a lookup of a new place
        self._refine = False  # true after a quick lookup, until the full one is ready
        self._seen = 0
        self.graph = Graph()
        self._queued = None  # a push made during a lookup
        self.likely = []  # the likeliest nodes and their chances, when your eyes changed the choice
        self._choices = deque()  # recent (time, choice)
        self._by_chin = None  # (time, gaze) of the last push, while the chin has the last word

    def settle(self, now):
        """Call after a click, when a squint may have moved the head."""
        self._chin.settle(now)
        self._away_since = None

    def _turning(self):
        """True if your eyes and head just went the same way together."""
        (_, eyes, head), (_, eyes_now, head_now) = self._gazes[0], self._gazes[-1]
        if head is None or head_now is None:
            return False
        looked = eyes_now[0] - eyes[0], eyes_now[1] - eyes[1]
        turned = head_now[0] - head[0], head_now[1] - head[1]
        far, degrees = math.hypot(*looked), math.hypot(*turned)
        if degrees < TURN_DEGREES or far < max(TURN_GAZE + 10 * degrees, GAZE_PER_DEGREE * degrees):
            return False
        return looked[0] * turned[0] + looked[1] * turned[1] > 0.6 * far * degrees

    def _chin_moving(self):
        """Also remembers where you looked just before the chin started."""
        if not (self._chin.pushing or self._chin.starting):
            self._before_push = None
            return False
        self._before_push = self._before_push or self._gazes[0]
        return True

    def _looked_away(self):
        """True if your eyes made a big movement that a chin push doesn't explain."""
        _, eyes, head = self._before_push
        _, eyes_now, head_now = self._gazes[-1]
        degrees = math.dist(head, head_now) if head and head_now else 0
        return math.dist(eyes, eyes_now) > max(FAR_LOOK, GAZE_PER_DEGREE * degrees)

    def _landed(self, now):
        recent = [gaze for time, gaze, _ in self._gazes if now - time <= LANDED_SECONDS]
        return max(math.dist(recent[-1], gaze) for gaze in recent) < LANDED_POINTS

    def look(self, x, y, now, head=None):
        """Decide from your gaze and head whether to move the area. Returns True
        if self.scan changed."""
        self.turned = False
        self._gazes.append((now, (x, y), head))
        while now - self._gazes[0][0] > GLANCE_SECONDS:
            self._gazes.popleft()
        chin_moving = self._chin_moving()
        if self._waiting:
            if self._moving_with is None and self.area.distance(x, y) > AWAY_MARGIN and self._landed(now):
                self._jump_to(x, y)  # your eyes went on already
                return True
            return False
        if self.area is not None:
            outside = self.area.distance(x, y) > AWAY_MARGIN
            if chin_moving and not self._looked_away():
                self._away_since = None  # moving your chin disturbs the gaze, so wait and see
                return False
            if outside and self._turning():
                self._turn_seen = now
            if outside and now - self._turn_seen < GLANCE_SECONDS and self._landed(now):
                self.turned = True
                self._jump_to(x, y)
                return True
            if not outside:
                self._away_since = None
                return False
            if self._away_since is None:
                self._away_since = now
            if now - self._away_since < (AWAY_SECONDS if self.choice else EMPTY_SECONDS) or not self._landed(now):
                return False
        self._jump_to(x, y)
        return True

    def pick(self, targets, gaze, head, now, complete=True):
        """Update both boxes. targets are the things in self.scan, or None if
        that lookup isn't ready yet. complete is False if small things may be missing."""
        self.step, self.likely = None, []
        self._follow(gaze)
        if targets is None:
            # Keep listening to the chin; a push made now is done once we know what's there.
            self._queued = self._chin.update(*head, now) or self._queued
            return self.choice
        if self._waiting:
            self._waiting, self._away_since = False, None
            stepped = self._stepped_to(targets)
            self.area = wrap(targets, *(stepped.center if stepped else gaze), self._size)
            if stepped is None:
                self.choice = None
                self._refine = not complete
        elif self._refine and complete:
            # Now the small things are known too, so choose once more.
            self._refine, self.choice = False, None
        self.graph.update(targets)
        self._keep_choice(gaze, now)
        self._choices.append((now, self.choice))
        while now - self._choices[0][0] > 2 * REACT_SECONDS:
            self._choices.popleft()

        was_pushing = self._chin.pushing
        step = self._chin.update(*head, now) or self._queued
        if self._chin.pushing and not was_pushing:
            self.choice = self.recall(now)  # and it stays that until the push is over
        self.step, self._queued = step, None
        if step:
            self._refine = False  # you're choosing already
            new = self.graph.connection(self._standing(), step)
            self._by_chin = now, gaze
            if new is not None:
                self.choice, self._seen = new, now
                if not self.area.holds(new):  # past the edge: take the area along
                    self._take_area_along(new)
        return self.choice

    def _follow(self, gaze):
        if self.spot is None or math.dist(self.spot.center, gaze) > SPOT_SLACK:
            box = Area.around(*gaze, SPOT_SIZE, SPOT_SIZE, self._size)
            self.spot = Target(None, "spot", box.x, box.y, box.width, box.height)

    def _jump_to(self, x, y):
        """Your eyes went elsewhere: show the area there now, and fit it to what's there later."""
        self._go_to(x, y)
        self.area = Area.around(x, y, FIRST_WIDTH, FIRST_HEIGHT, self._size)
        self.choice = self._away_since = self._by_chin = self._queued = None
        self._chin.settle(self._gazes[-1][0] if self._gazes else 0, looked=True)
        self._choices.clear()

    def _take_area_along(self, target):
        self._go_to(*target.center)
        self._moving_with = target.element

    def _go_to(self, x, y):
        self.scan = Area.around(x, y, SCAN_WIDTH, SCAN_HEIGHT, self._size)
        self._waiting, self._moving_with = True, None

    def _stepped_to(self, targets):
        if self._moving_with is None:
            return None
        return next((t for t in targets if t.element == self._moving_with), self.choice)

    @property
    def chin(self):
        return self._chin

    @property
    def steering(self):
        """True while your chin is choosing."""
        return bool(self._by_chin or self._chin.pushing or self._chin.starting)

    def _standing(self):
        """The node a push starts from. In something huge, like a whole page of text,
        that's the spot you're looking at, or its middle and edges would be too far off."""
        if self.choice is None or self.choice.width * self.choice.height <= BIG:
            return self.choice or self.spot
        spot = self.spot
        return Target(self.choice.element, self.choice.role, spot.x, spot.y, spot.width, spot.height)

    def picture(self):
        """The graph inside the area, for drawing. None while there's nothing to show."""
        if self.area is None or self._waiting or not self.graph.nodes:
            return None
        shown = [node for node in self.graph.nodes if self.area.holds(node)]
        return self.graph.picture(shown, self.choice and self._standing()) if shown else None

    def recall(self, now):
        """The choice from just before a push or squint disturbed your gaze."""
        if self._by_chin or not self._choices:
            return self.choice
        earlier = [choice for time, choice in self._choices if time <= now - REACT_SECONDS]
        choice = earlier[-1] if earlier else self._choices[0][1]
        return choice and (self.graph.find(choice.element) or self.choice)

    def _looks(self, gaze, now):
        """Where you looked lately, leaving out the way here."""
        looks = [(time, eyes) for time, eyes, _ in self._gazes if self.area.distance(*eyes) <= AWAY_MARGIN]
        return looks or [(now, gaze)]

    def _keep_choice(self, gaze, now):
        if self.choice is None:
            # Wrap again, as what's here may have changed since last time.
            area = wrap(self.graph.nodes, *gaze, self._size)
            inside = [t for t in self.graph.nodes if area.holds(t)]
            if inside:
                self.area, self._seen, self._by_chin = area, now, None
                self._choose(inside, gaze, now)
            return
        same = self.graph.find(self.choice.element)
        if same is not None:
            self.choice, self._seen = same, now  # follows scrolling
        elif now - self._seen > KEEP_SECONDS:
            self.choice = None  # it's gone, for example after opening a folder
            self._chin.settle(now)
            return
        else:
            return
        if self._chin.pushing or self._chin.starting:
            if self._by_chin:
                self._by_chin = now, gaze  # where you look once the push is over
            return
        if self._by_chin:
            pushed_at, looked_at = self._by_chin
            if now - pushed_at < RELEASE_SECONDS or math.dist(gaze, looked_at) < RELEASE_POINTS:
                return
            self._by_chin = None
        if self.area.distance(*gaze) <= AWAY_MARGIN:
            # Also things at the edge that the area doesn't fully cover.
            self._choose([t for t in self.graph.nodes if self.area.holds(t) or t.distance(*gaze) < AWAY_MARGIN], gaze, now)
            if self.choice and not self.area.holds(self.choice):
                self._take_area_along(self.choice)

    def _choose(self, among, gaze, now):
        scores = self.graph.scores(self._looks(gaze, now), now, among)
        new = self.graph.choose(scores, self.choice, now)
        if new is not None and (self.choice is None or new.element != self.choice.element):
            self.likely = chances(scores)
        self.choice = new
