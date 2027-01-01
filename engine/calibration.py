"""Collects measurements while you look at dots, then fits and tests a model."""
import numpy as np
import Quartz

from gaze import GazeModel, head_angles, openness
from squint import ExpressionModel

MIN_SAMPLES = 8
SCREEN_CM = np.array([30.2, 19.6])  # only the shape matters here
STRENGTHS = [0.3, 1, 3, 10]
MIN_PUSH = 2.0  # degrees; a smaller chin movement is hard to tell from sitting still


class CalibrationError(Exception):
    pass


class Calibration:
    def __init__(self, run_id):
        self.run_id = run_id
        self.dots = []  # each: {"x", "y", "test", "moving", "samples"}
        self.faces = {"relaxed": [], "squint": [], "closed": []}
        self.chin = []  # each: {"pose": "center", "up", ..., "angles": [(right, down), ...]}
        self.in_face_lesson = False  # closing your eyes is part of the lesson
        self._current = None
        self._pose = None

    def show_dot(self, x, y, test, moving=False):
        self._current = {"x": x, "y": y, "test": test, "moving": moving, "samples": []}
        self.dots.append(self._current)

    def hide_dot(self):
        self._current = None

    def show_pose(self, pose):
        """pose is relax, smile, squint, close, a chin direction like
        "chin up" or "chin center", or None when finished."""
        self._pose, self.in_face_lesson = pose, True
        if pose and pose.startswith("chin "):
            self.chin.append({"pose": pose.removeprefix("chin "), "angles": []})

    def add(self, measurements, face):
        if self._current is not None:
            self._current["samples"].append(measurements)
        # Looking around and smiling both count as not squinting.
        if self._current is not None or self._pose:
            kind = {"squint": "squint", "close": "closed"}.get(self._pose, "relaxed")
            self.faces[kind].append(face)
        if self._pose and self._pose.startswith("chin "):
            self.chin[-1]["angles"].append(head_angles(measurements))

    def learn_chin(self):
        """Return how far (right, down) your head goes for each direction, in degrees."""
        pushes, rest = {}, None
        for step in self.chin:
            if len(step["angles"]) < MIN_SAMPLES:
                raise CalibrationError("Your face wasn't clearly visible during the chin lesson. Please try again.")
            angles = np.median(step["angles"], axis=0)
            if step["pose"] == "center":
                rest = angles
            else:
                pushes.setdefault(step["pose"], []).append(angles - rest)
        moves = {pose: np.mean(tries, axis=0) for pose, tries in pushes.items()}
        for pose, move in moves.items():
            if np.linalg.norm(move) < MIN_PUSH:
                raise CalibrationError(f"I couldn't see your chin move for “{pose}”. Push a little further.")
        names = list(moves)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                # Opposite is -1, sideways is 0, and the same way is 1.
                alike = moves[a] @ moves[b] / np.linalg.norm(moves[a]) / np.linalg.norm(moves[b])
                if alike > 0.8:
                    raise CalibrationError(f"Your chin moved the same way for “{a}” and “{b}”. Please try again.")
        return {pose: move.round(2).tolist() for pose, move in moves.items()}

    def learn_face(self, open_level):
        """Return (squint model, closed model). Either is None if it wasn't clear."""
        # The last number is eye openness: leave blinks out of the relaxed faces.
        relaxed = [face for face in self.faces["relaxed"] if face[-1] > 0.5 * open_level]
        squint, closed = self.faces["squint"], self.faces["closed"]
        if min(len(relaxed), len(squint), len(closed)) < 2 * MIN_SAMPLES:
            return None, None
        return ExpressionModel.fit(relaxed, squint), ExpressionModel.fit([*relaxed, *squint], closed)

    def finish(self, screen_cm):
        """Return (model, report). screen_cm is the page's (width, height)."""
        self.hide_dot()
        learn = [self._clean(dot) for dot in self.dots if not dot["test"]]
        test = [self._clean(dot) for dot in self.dots if dot["test"] and not dot["moving"]]
        moving = [self._clean(dot) for dot in self.dots if dot["test"] and dot["moving"]]
        if not learn or not test:
            raise CalibrationError("Calibration ended early. Please try again.")
        every = learn + test + moving
        missed = sum(len(samples) < MIN_SAMPLES for _, samples in every)
        if missed:
            raise CalibrationError(
                f"Your eyes weren't clearly visible for {missed} of {len(every)} dots. "
                "Check your lighting, face the camera, and try again."
            )
        model = fit(learn, best_strength(learn, screen_cm))
        return model, report(model, test, moving, screen_cm)

    @staticmethod
    def _clean(dot):
        """Drop blinks: frames with eyes far more closed than usual for this dot."""
        samples = np.array(dot["samples"])
        if len(samples):
            level = openness(samples)
            samples = samples[level > 0.7 * np.median(level)]
        return (dot["x"], dot["y"]), samples


def fit(dots, strength):
    measurements = np.vstack([samples for _, samples in dots])
    targets = np.vstack([np.tile(target, (len(samples), 1)) for target, samples in dots])
    # Moving dots have about 5 times the frames. They should count for more, or the
    # dot flies off when the head tips down, but not so much that corners suffer.
    usual = np.median([len(samples) for _, samples in dots])
    importance = np.concatenate([
        np.full(len(samples), (usual / len(samples)) ** 0.25) for _, samples in dots
    ])
    return GazeModel.fit(measurements, targets, strength, importance)


def refit(saved_dots):
    """Learn again from an earlier calibration's dots, after the model improved."""
    learn = [Calibration._clean(dot) for dot in saved_dots if not dot["test"]]
    learn = [dot for dot in learn if len(dot[1]) >= MIN_SAMPLES]
    return fit(learn, best_strength(learn, SCREEN_CM))


def best_strength(dots, screen_cm):
    """Hide each learning dot in turn and keep the setting that guesses it best."""
    def error(strength):
        misses = []
        for i, (target, samples) in enumerate(dots):
            model = fit(dots[:i] + dots[i + 1:], strength)
            misses.append(frame_miss(model, target, samples, screen_cm))
        return np.mean(misses)

    return min(STRENGTHS, key=error)


def frame_miss(model, target, samples, screen_cm):
    """Average miss of single frames, so drifting back and forth can't cancel out."""
    return np.linalg.norm((model.predict(samples) - target) * screen_cm, axis=1).mean()


def report(model, dots, moving, screen_cm):
    results, misses, shakes = [], [], []
    for target, samples in dots:
        guesses = model.predict(samples)
        guess = guesses.mean(axis=0)
        misses.append((guess - target) * screen_cm)
        spread = np.linalg.norm((guesses - guess) * screen_cm, axis=1)
        shakes.append(np.sqrt(np.mean(spread**2)))
        results.append({"target": list(target), "guess": guess.tolist()})
    misses = np.array(misses)
    distances = np.linalg.norm(misses, axis=1)
    return {
        "missCm": round(float(distances.mean()), 2),
        "worstCm": round(float(distances.max()), 2),
        "sidewaysCm": round(float(np.abs(misses[:, 0]).mean()), 2),
        "verticalCm": round(float(np.abs(misses[:, 1]).mean()), 2),
        "shakeCm": round(float(np.mean(shakes)), 2),
        "movingCm": round(float(np.mean(
            [frame_miss(model, *dot, screen_cm) for dot in moving]
        )), 2) if moving else None,
        "dots": results,
    }


def page_size_cm(screen, page):
    """Physical size of the fullscreen page on whichever display it's on."""
    displays = Quartz.CGGetActiveDisplayList(16, None, None)[1]
    chosen = Quartz.CGMainDisplayID()
    for display in displays:
        size = Quartz.CGDisplayBounds(display).size
        if (size.width, size.height) == (screen["width"], screen["height"]):
            chosen = display
            break
    width = Quartz.CGDisplayScreenSize(chosen).width / 10
    return np.array([width, width * page["height"] / page["width"]])
