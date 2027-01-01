"""Learns your own squint and closed eyes, and turns a held squint into one click."""
import numpy as np

# MediaPipe's expression scores (0 to 1) that change when squinting.
EXPRESSIONS = [
    "eyeSquintLeft", "eyeSquintRight", "eyeBlinkLeft", "eyeBlinkRight",
    "browDownLeft", "browDownRight", "cheekSquintLeft", "cheekSquintRight",
    "mouthSmileLeft", "mouthSmileRight",
]
HOLD_SECONDS = 0.3   # longer than a normal blink
REST_SECONDS = 1.0   # shortest gap between clicks; a wavering squint once clicked twice


def features(expressions, openness):
    return np.array([*(expressions.get(name, 0.0) for name in EXPRESSIONS), openness])


class ExpressionModel:
    """Scores a face from about 0 (not this expression) to about 1 (this one)."""

    def __init__(self, weights, offset):
        self.weights, self.offset = np.asarray(weights), offset

    @classmethod
    def fit(cls, others, examples):
        """others are faces that must not count, like smiling or looking around."""
        others, examples = np.asarray(others), np.asarray(examples)
        gap = examples.mean(axis=0) - others.mean(axis=0)
        spread = np.cov(others.T) + np.cov(examples.T) + 0.002 * np.eye(len(gap))
        weights = np.linalg.solve(spread, gap)
        # Put 0.5 halfway between a high score for others and a low one for examples.
        low = np.percentile(others @ weights, 98)
        high = np.percentile(examples @ weights, 25)
        if high - low < 0.25 * (weights @ gap):
            return None  # too similar to tell apart safely
        middle, size = (low + high) / 2, weights @ gap
        return cls(weights / size, float(0.5 - middle / size))

    def score(self, sample):
        return float(np.asarray(sample) @ self.weights + self.offset)

    def to_dict(self):
        return {"weights": self.weights.tolist(), "offset": self.offset}


class SquintClicker:
    def __init__(self):
        self.active = False  # squinting now, so the target should stay put
        self._since = None
        self._clicked = False
        self._last_click = -REST_SECONDS

    def update(self, score, eyes_closed, now):
        """Return True on the one frame where a click should happen."""
        # Starting takes a clearer squint than continuing, to avoid flicker.
        self.active = not eyes_closed and score > (0.35 if self.active else 0.5)
        if not self.active:
            self._since, self._clicked = None, False
            return False
        if self._since is None:
            self._since = now
        if self._clicked or now - self._since < HOLD_SECONDS or now - self._last_click < REST_SECONDS:
            return False
        self._clicked, self._last_click = True, now
        return True
