"""Detects closing both eyes on purpose: the hands-free "button"."""
import subprocess

CONTINUE_SECONDS = 1.5
CALIBRATE_SECONDS = 4.0


def play(name):
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{name}.aiff"])


class EyesClosed:
    """Reports an action when the eyes open again after a long close.

    A sound marks each stage, because you can't see the screen meanwhile.
    """

    def __init__(self, play=play):
        self._play = play
        self._usual = None  # how open the eyes normally are; adapts slowly
        self._since = None
        self._stage = 0

    @property
    def closed(self):
        return self._since is not None

    def update(self, openness, now, closed=None):
        """openness is None when no face is visible. closed says whether the eyes
        are shut, if that has been learned. Returns an action or None."""
        if openness is None:
            self._since, self._stage = None, 0
            return None
        if self._usual is None:
            self._usual = openness

        if closed is None:  # not learned yet, so make a rough guess
            closed = openness < 0.5 * self._usual
        if closed:
            if self._since is None:
                self._since = now
            held = now - self._since
            if self._stage == 0 and held >= CONTINUE_SECONDS:
                self._stage = 1
                self._play("Tink")
            elif self._stage == 1 and held >= CALIBRATE_SECONDS:
                self._stage = 2
                self._play("Glass")
            return None

        self._usual += 0.02 * (openness - self._usual)
        action = (None, "continue", "calibrate")[self._stage]
        self._since, self._stage = None, 0
        return action
