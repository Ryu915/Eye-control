"""Guesses which component you want.

Each component is a node, connected to its neighbors up, down, left and right.
Every node gets a score from where your eyes have been lately and from what kind
of thing it is. A chin push follows a connection from the current node.
"""
import math

GAZE_ERROR = 40      # points (0.8 cm); lower means distance matters more
MEMORY_SECONDS = 0.25  # looks count for less as they get older
WORST = -8.0         # a single wild look can't rule a node out by more than this
TEXT_PENALTY = 0.3   # plain text is rarely what you want to click...
TEXT = {"AXStaticText", "AXImage", "AXGroup"}  # ...unless you look right at it
BIG_PENALTY = 1.5    # ...and even less for a huge box that holds other things
BIG = 60_000         # square points
SWITCH_LEAD = 0.5    # another node must be this much likelier (1.6 times) to take over...
SWITCH_SECONDS = 0.3 # ...for this long, so the box doesn't flicker
STEPS = [(-1, 0), (1, 0), (0, -1), (0, 1)]


def neighbor(targets, current, step):
    """The closest target in the direction of the step."""
    best, best_cost = None, None
    for target in targets:
        if target.element == current.element:
            continue
        tx, ty = target.center[0] - current.center[0], target.center[1] - current.center[1]
        # Only things past the current one's edge count, not things around it.
        if step[0]:
            beyond = target.x + target.width / 2 > current.x + current.width if step[0] > 0 \
                else target.x + target.width / 2 < current.x
            along, sideways = tx * step[0], _gap(target.y, target.height, current.y, current.height)
        else:
            beyond = target.y + target.height / 2 > current.y + current.height if step[1] > 0 \
                else target.y + target.height / 2 < current.y
            along, sideways = ty * step[1], _gap(target.x, target.width, current.x, current.width)
        if not beyond or sideways > along:
            continue
        # Strongly prefer the same row or column.
        cost = along + 3 * sideways + (60 if sideways else 0)
        if best is None or cost < best_cost:
            best, best_cost = target, cost
    return best


def _gap(a, a_size, b, b_size):
    return max(a - b - b_size, b - a - a_size, 0)


def without_copies(targets):
    """Some apps list a button and its text as two things in the same place."""
    places = {}
    for target in targets:
        place = tuple(round(n / 4) for n in (target.x, target.y, target.width, target.height))
        if place not in places or places[place].role in TEXT:
            places[place] = target
    return list(places.values())


class Graph:
    def __init__(self, big=BIG):
        self.nodes = []
        self._big = big
        self._source = None
        self._links = {}  # filled in when needed
        self._rival = None  # (element, since) of a node about to take over

    def update(self, targets):
        if targets is not self._source:
            self._source, self.nodes, self._links = targets, without_copies(targets), {}

    def connection(self, node, step):
        """The node a chin push leads to, or None."""
        key = node.element, node.center, tuple(step)
        if node.element is None:  # an empty spot, which isn't part of the graph
            return neighbor(self.nodes, node, step)
        if key not in self._links:
            self._links[key] = neighbor(self.nodes, node, step)
        return self._links[key]

    def picture(self, shown, current):
        """What to draw: (dots, lines, bright lines), all as screen points. Bright
        lines lead to where a chin push would go from the current node."""
        inside = {node.element for node in shown}
        lines = set()
        for node in shown:
            for step in STEPS:
                other = self.connection(node, step)
                if other is not None and other.element in inside:
                    lines.add(tuple(sorted((node.center, other.center))))
        bright = [] if current is None else [
            (current.center, other.center) for step in STEPS if (other := self.connection(current, step))
        ]
        return tuple(node.center for node in shown), tuple(sorted(lines)), tuple(bright)

    def find(self, element):
        return next((node for node in self.nodes if node.element == element), None)

    def scores(self, looks, now, among=None):
        """[(score, node), ...], best first. looks are recent (time, (x, y))."""
        weights = [math.exp((time - now) / MEMORY_SECONDS) for time, _ in looks]
        total = sum(weights)
        found = []
        for node in self.nodes if among is None else among:
            fit = sum(
                weight * max(-((node.score(*gaze) / GAZE_ERROR) ** 2) / 2, WORST)
                for weight, (_, gaze) in zip(weights, looks)
            ) / total
            if node.role in TEXT:
                fit -= BIG_PENALTY if node.width * node.height > self._big else TEXT_PENALTY
            found.append((fit, node))
        return sorted(found, key=lambda item: -item[0])

    def choose(self, scores, current, now):
        """The best node, unless the current one is still nearly as likely."""
        if not scores:
            return current
        best_score, best = scores[0]
        held = next((s for s, node in scores if current and node.element == current.element), None)
        if held is None or best.element == current.element:
            self._rival = None
            return best
        if best_score - held < SWITCH_LEAD:
            self._rival = None
            return current
        if self._rival is None or self._rival[0] != best.element:
            self._rival = best.element, now
        if now - self._rival[1] < SWITCH_SECONDS:
            return current
        self._rival = None
        return best


def chances(scores, count=3):
    """[(node, chance from 0 to 1), ...] for the likeliest few."""
    top = scores[0][0] if scores else 0
    powers = [math.exp(score - top) for score, _ in scores]
    return [(node, power / sum(powers)) for power, (_, node) in zip(powers, scores[:count])]
