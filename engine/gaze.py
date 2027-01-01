"""Turns face points into a screen position.

Screen positions are fractions of the screen:
(0, 0) is the top left and (1, 1) is the bottom right.
"""
import math
from collections import deque

import numpy as np

# For each eye: left corner, right corner, upper lid, lower lid, iris center.
EYES = [(33, 133, 159, 145, 468), (362, 263, 386, 374, 473)]

# How much each measurement typically varies. Dividing by these puts them on
# a similar scale, so the model doesn't over-trust tiny changes.
SCALE = np.array([0.1, 0.05, 0.1, 0.2, 0.2, 0.2])
OPENNESS = 2


def measure(points, head, aspect):
    """Return the 6 numbers the gaze model uses. aspect = width / height.

    iris sideways, iris up/down, eye openness (average of both eyes),
    then head turn, nod and tilt in radians.
    """
    points = np.asarray(points) * [aspect, 1]
    eyes = []
    for left, right, top, bottom, iris in EYES:
        # Measure relative to the eye's own corners and width, so moving
        # around in the picture matters less.
        across = points[right] - points[left]
        width = np.linalg.norm(across)
        across = across / width
        down = np.array([-across[1], across[0]])
        offset = points[iris] - (points[left] + points[right]) / 2
        eyes.append([
            offset @ across / width,
            offset @ down / width,
            np.linalg.norm(points[top] - points[bottom]) / width,
        ])

    rotation = head[:3, :3] / np.linalg.norm(head[:3, :3], axis=0)
    x, y, z = head[:3, 3]
    # Head angles are measured from the line between the face and the camera.
    # That accounts for sitting higher, lower or to one side, so the model
    # never has to learn head position (which it used to get badly wrong).
    turn = math.atan2(rotation[0, 2], rotation[2, 2]) - math.atan2(-x, -z)
    nod = math.asin(float(np.clip(-rotation[1, 2], -1, 1))) - math.asin(y / math.hypot(x, y, z))
    tilt = math.atan2(rotation[1, 0], rotation[1, 1])
    return np.array([*np.mean(eyes, axis=0), turn, nod, tilt], dtype=float)


def head_angles(measurements):
    """Return (right, down) in degrees, from the person's point of view."""
    # The camera picture isn't mirrored, so turning right looks like left.
    return round(-math.degrees(measurements[3]), 3), round(math.degrees(measurements[4]), 3)


def tilt_angle(measurements):
    """Degrees, positive when the head leans to the person's right shoulder."""
    return round(math.degrees(measurements[5]), 2)


def openness(measurements):
    return np.asarray(measurements)[..., OPENNESS]


class GazeModel:
    """Ridge regression: a weighted sum of measurements gives x and y."""

    def __init__(self, center, term_means, weights, offset, open_level, limits=None):
        self.limits = None if limits is None else np.asarray(limits)  # lowest and highest seen
        self.center = np.asarray(center)
        self.term_means = np.asarray(term_means)
        self.weights = np.asarray(weights)
        self.offset = np.asarray(offset)
        self.open_level = open_level

    @staticmethod
    def _terms(measurements, center, limits):
        measurements = np.atleast_2d(measurements)
        z = (measurements - center) / SCALE
        # Beyond what calibration showed, curves can shoot off anywhere. Eyes
        # open wide with the head down once sent the dot off the screen.
        known = (np.clip(measurements, *limits) - center) / SCALE
        z[:, OPENNESS] = known[:, OPENNESS]
        side, vertical, lids, turn, nod = known[:, :5].T
        # Squared terms allow for the eye being round and the screen flat. The
        # lids follow the eyes up and down, and turning the head changes how far
        # the eyes need to go. Both help most in the corners.
        curves = np.column_stack([
            side**2, vertical**2, side * vertical, lids * vertical, lids**2,
            vertical * nod, side * turn,
        ])
        return np.hstack([z, curves])

    @classmethod
    def fit(cls, measurements, targets, strength, importance=None):
        """importance: how much each measurement counts; equal if left out."""
        measurements, targets = np.asarray(measurements), np.asarray(targets)
        center = measurements.mean(axis=0)
        lowest, highest = np.percentile(measurements, [1, 99], axis=0)
        margin = 0.1 * (highest - lowest)
        limits = np.array([lowest - margin, highest + margin])
        terms = cls._terms(measurements, center, limits)
        importance = np.ones(len(terms)) if importance is None else np.asarray(importance)
        term_means = np.average(terms, axis=0, weights=importance)
        offset = np.average(targets, axis=0, weights=importance)
        a = terms - term_means
        weighted = a * importance[:, None]
        # "strength" keeps weights small, so noise isn't mistaken for a pattern.
        weights = np.linalg.solve(
            weighted.T @ a + strength * np.eye(a.shape[1]), weighted.T @ (targets - offset)
        )
        return cls(center, term_means, weights, offset, float(np.median(openness(measurements))), limits)

    @property
    def outdated(self):
        """True if this was saved by an older version."""
        return self.limits is None

    def predict(self, measurements):
        terms = self._terms(measurements, self.center, self.limits)
        return (terms - self.term_means) @ self.weights + self.offset

    def is_blink(self, measurements):
        return openness(measurements) < 0.5 * self.open_level

    def to_dict(self):
        return {
            "center": self.center.tolist(),
            "term_means": self.term_means.tolist(),
            "weights": self.weights.tolist(),
            "offset": self.offset.tolist(),
            "open_level": self.open_level,
            "limits": self.limits.tolist(),
        }


class Blink:
    """Notices the lids moving quickly. The gaze estimate jumps wildly then,
    mostly downward, even in a blink that never fully shuts the eyes."""

    def __init__(self):
        self._recent = deque()
        self._since = None

    def update(self, level, usual, now):
        """level is eye openness, usual is its normal value. Returns True
        until the lids have settled again."""
        self._recent.append((now, level))
        while now - self._recent[0][0] > 0.3:
            self._recent.popleft()
        levels = [value for _, value in self._recent]
        if self._since is None:
            if level < 0.85 * max(levels):
                self._since = now
        else:
            last = levels[-4:]
            steady = len(last) == 4 and max(last) - min(last) < 0.05 * max(last)
            # Looking down lowers the lids too, but they stay well open.
            if (steady and level > 0.65 * usual) or now - self._since > 1:
                self._since = None
                self._recent = deque([(now, level)])
        return self._since is not None


class Smoother:
    """Smooths strongly when the eyes are still, and lightly when they jump.

    This is a One Euro filter, after a median of the last 3 positions that
    removes single-frame spikes.
    """

    def __init__(self, min_cutoff=0.35, beta=3.0, jitter=0.5):
        # jitter: speed, in screens per second, that is treated as standing still
        self.min_cutoff, self.beta, self.jitter = min_cutoff, beta, jitter
        self._recent = []
        self.value = self._speed = self._time = None

    @staticmethod
    def _blend(cutoff, dt):
        return 1 / (1 + 1 / (2 * math.pi * cutoff * dt))

    def __call__(self, value, now):
        # Past the edge there's nothing to look at; clipping makes returning quick.
        value = np.clip(np.asarray(value, dtype=float), 0, 1)
        if self.value is None or now - self._time > 0.5:
            self._recent = [value]
            self.value, self._speed, self._time = value, np.zeros_like(value), now
            return value
        self._recent = [*self._recent[-2:], value]
        value = np.median(self._recent, axis=0)
        dt = max(now - self._time, 1e-3)
        speed = (value - self.value) / dt
        self._speed = self._speed + self._blend(1.0, dt) * (speed - self._speed)
        cutoff = self.min_cutoff + self.beta * max(0, np.linalg.norm(self._speed) - self.jitter)
        self.value = self.value + self._blend(cutoff, dt) * (value - self.value)
        self._time = now
        return self.value
