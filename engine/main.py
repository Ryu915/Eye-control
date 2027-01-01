"""Camera -> face tracker -> React app. Run with: uv run python main.py"""
import argparse
import base64
import contextlib
import json
import queue
import subprocess
import sys
import time
from pathlib import Path

import ApplicationServices
import cv2
import numpy as np

from calibration import Calibration, CalibrationError, page_size_cm, refit
from gaze import Blink, GazeModel, Smoother, head_angles, measure, openness, tilt_angle
from gestures import EyesClosed, play
from live import OWN_CLICK_SECONDS, LiveCorrection, Mouse
from server import Broadcaster
from squint import ExpressionModel, SquintClicker, features
from tracker import FaceTracker

PREVIEW_WIDTH = 640
VERSION = 9  # the page checks this, to say when the engine needs a restart
MODEL_VERSION = 3  # changes only when old calibrations stop working
SAVED_MODEL = Path(__file__).parent / "data" / "calibration.json"
SAVED_SAMPLES = SAVED_MODEL.parent / "samples.json"


def open_source(args):
    if args.video:
        source = cv2.VideoCapture(args.video)
    else:
        source = cv2.VideoCapture(args.camera, cv2.CAP_AVFOUNDATION)
        source.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        source.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    if not source.isOpened():
        raise SystemExit(
            "Could not open the camera. Allow your terminal app in System Settings > "
            "Privacy & Security > Camera, restart the terminal, and try again."
        )
    return source


def encode_preview(frame):
    height, width = frame.shape[:2]
    size = (PREVIEW_WIDTH, round(height * PREVIEW_WIDTH / width))
    _, jpeg = cv2.imencode(".jpg", cv2.resize(frame, size), [cv2.IMWRITE_JPEG_QUALITY, 70])
    return base64.b64encode(jpeg).decode()


def load_models():
    """Return (gaze, squint, closed eyes, chin) from the last calibration, or Nones."""
    if SAVED_MODEL.exists():
        saved = json.loads(SAVED_MODEL.read_text())
        if saved.get("version") == MODEL_VERSION:
            faces = [saved.get(name) for name in ("squint", "closed")]
            gaze = GazeModel(**saved["gaze"])
            if gaze.outdated:
                if not SAVED_SAMPLES.exists():
                    return None, None, None, None
                gaze = refit(json.loads(SAVED_SAMPLES.read_text())["dots"])
            return gaze, *(face and ExpressionModel(**face) for face in faces), saved.get("chin")
    return None, None, None, None


class GazeSession:
    """Holds the current gaze model and any calibration in progress."""

    def __init__(self):
        self.model, self.squint, self.closed, self.chin = load_models()
        self.live = self.model and LiveCorrection(self.model)
        self.learning = True
        self._own_click = -OWN_CLICK_SECONDS
        self.calibration = None
        self.navigating = False
        self.watching = False  # you're using the mouse and keyboard; only look on
        self.needs_access = False
        self.result = None  # sent with every frame, so React can't miss it
        self.action = {"id": 0, "kind": None}  # latest hands-free command
        self._eyes = EyesClosed()
        self.clicker = SquintClicker()
        self.click = False
        self._blink = Blink()
        self.tilt = None  # degrees, positive to the right shoulder
        self.head = None  # degrees (right, down), for steering with the chin
        self._smooth = Smoother()
        self.trace = {}  # what's behind each decision, for the recorder

    def handle(self, message):
        kind = message["type"]
        if kind == "start":
            self.navigating = False
            self.calibration = Calibration(message["id"])
            self.result = None
        elif kind == "navigate":
            self._set_navigating(message["on"])
        elif self.calibration is None or message["id"] != self.calibration.run_id:
            return  # left over from a cancelled calibration
        elif kind == "dot":
            self.calibration.show_dot(message["x"], message["y"], message["test"], message["moving"])
        elif kind == "dotEnd":
            self.calibration.hide_dot()
        elif kind == "pose":
            if message["pose"] is None and message["was"] == "close":
                play("Tink")  # you can't see that it's time to open them
            self.calibration.show_pose(message["pose"])
        elif kind == "cancel":
            self.calibration = None
        elif kind == "finishLesson":
            self._finish_lesson()
        elif kind == "finish":
            self._finish(page_size_cm(message["screen"], message["page"]))

    def _set_navigating(self, on):
        if on:
            # Shows the macOS permission request if access is missing.
            self.needs_access = not ApplicationServices.AXIsProcessTrustedWithOptions(
                {ApplicationServices.kAXTrustedCheckOptionPrompt: True}
            )
        self.navigating = on and self.model is not None and not self.needs_access

    def _finish(self, screen_cm):
        run_id = self.calibration.run_id
        try:
            self.model, report = self.calibration.finish(screen_cm)
        except CalibrationError as error:
            self.result = {"id": run_id, "error": str(error)}
        else:
            self.squint, self.closed = self.calibration.learn_face(self.model.open_level)
            try:
                self.chin = self.calibration.learn_chin() or None
            except CalibrationError:
                self.chin = None  # keep the rest; the chin lesson runs again on its own
            self._save()
            self.live = LiveCorrection(self.model)
            self._smooth = Smoother()
            self.clicker = SquintClicker()
            self.result = {"id": run_id, **report, "faceLearned": self.face_learned}
        self.calibration = None

    @property
    def face_learned(self):
        return self.squint is not None and self.closed is not None

    def _finish_lesson(self):
        """A short lesson: learn the face, the chin or both, but keep the gaze model."""
        lesson = self.calibration
        run_id, self.calibration = lesson.run_id, None
        taught_face = bool(lesson.faces["squint"])
        try:
            chin = lesson.learn_chin() if lesson.chin else self.chin
        except CalibrationError as error:
            self.result = {"id": run_id, "lesson": True, "error": str(error)}
            return
        if SAVED_SAMPLES.exists():
            # Earlier faces from looking around the screen are still good examples.
            saved = json.loads(SAVED_SAMPLES.read_text())
            lesson.dots = saved["dots"]
            for name, faces in saved["faces"].items():
                lesson.faces[name] = faces + lesson.faces[name]
            lesson.chin = lesson.chin or saved.get("chin", [])
        squint, closed = self.squint, self.closed
        if taught_face:
            squint, closed = lesson.learn_face(self.model.open_level)
        if squint is None or closed is None:
            self.result = {"id": run_id, "lesson": True, "error":
                           "Your squint and closed eyes looked too alike. Squint a bit less, or close your eyes fully."}
            return
        self.squint, self.closed, self.chin = squint, closed, chin
        self.clicker = SquintClicker()
        self.calibration = lesson
        self._save()
        self.calibration = None
        self.result = {"id": run_id, "lesson": True}
        self._set_navigating(True)

    def _save(self):
        SAVED_MODEL.parent.mkdir(exist_ok=True)
        SAVED_MODEL.write_text(json.dumps({
            "version": MODEL_VERSION,
            "gaze": self.model.to_dict(),
            "squint": self.squint and self.squint.to_dict(),
            "closed": self.closed and self.closed.to_dict(),
            "chin": self.chin,
        }))
        # Only measurements, no pictures. Lets us test model changes on real data.
        SAVED_SAMPLES.write_text(json.dumps(
            {"dots": self.calibration.dots, "faces": self.calibration.faces, "chin": self.calibration.chin},
            default=lambda array: array.round(5).tolist(),
        ))

    def update(self, points, head, expressions, aspect, now):
        """Return the smoothed gaze position, or None if it isn't known."""
        self.click, self.trace = False, {}
        measurements = measure(points, head, aspect) if points else None
        face = None if measurements is None else features(expressions, openness(measurements))
        on_the_job = self.watching and self.navigating  # closing your eyes means nothing then
        if face is None or on_the_job or (self.calibration and self.calibration.in_face_lesson):
            action = self._eyes.update(None, now)
        else:
            closed = self.closed and self.closed.score(face) > 0.5
            action = self._eyes.update(openness(measurements), now, closed)
        if action == "continue" and self.navigating:
            self.navigating = False  # handled here, so it works behind other windows
        elif action:
            self.navigating = False
            self.action = {"id": self.action["id"] + 1, "kind": action}
        self.head = None if measurements is None else head_angles(measurements)
        self.tilt = None if measurements is None else tilt_angle(measurements)
        if measurements is None:
            return None
        if self.calibration:
            self.calibration.add(measurements, face)
        self.trace["open"] = round(float(openness(measurements)), 4)
        self.trace["measured"] = measurements.round(5).tolist()  # to test model changes on real use
        if self.face_learned:
            score = self.squint.score(face)
            self.trace.update(squintScore=round(score, 2), closedScore=round(self.closed.score(face), 2))
            self.click = self.clicker.update(score, self._eyes.closed, now)
            if self.click:
                self._own_click = now
        if self.model is None:
            return None
        blinking = self._blink.update(openness(measurements), self.model.open_level, now)
        raw = self.model.predict(measurements)[0]
        self.trace["raw"] = np.round(raw, 4).tolist()  # before smoothing and holding
        held = ("closed" if self._eyes.closed else "squint" if self.clicker.active
                else "blink" if blinking or self.model.is_blink(measurements) else None)
        self.trace["held"] = held
        if held:
            return self._smooth.value  # hold still while the lids move
        if not self.learning or self.live is None:
            return self._smooth(raw, now)
        self.live.look(raw, now)
        self.trace["live"] = self.live.clicks if self.live.helping else 0  # clicks it corrects from
        return self._smooth(self.live.correct(raw), now)

    def mouse_clicked(self, position, now):
        """You clicked with the mouse, so you were most likely looking there."""
        squinted = self.navigating and not self.watching and now - self._own_click < OWN_CLICK_SECONDS
        if self.learning and self.live and not self.calibration and not squinted:
            self.live.click(position, now)


def start(script, *args, **options):
    return subprocess.Popen([sys.executable, str(Path(__file__).parent / script), *args], **options)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", type=int, default=0, help="try 1 or 2 if the wrong camera opens")
    parser.add_argument("--video", help="loop a video file instead of using the camera")
    parser.add_argument("--no-window", action="store_true", help="use a browser tab instead of the app window")
    parser.add_argument("--no-record", action="store_true", help="don't keep a diary of each session")
    parser.add_argument("--no-graph", action="store_true", help="don't draw the dots and lines")
    parser.add_argument("--watch", action="store_true",
                        help="only look on while you use the mouse and keyboard: no clicks, no boxes")
    parser.add_argument("--no-zoom", action="store_true", help="don't open the enlarged view when your eyes rest")
    parser.add_argument("--no-learn", action="store_true", help="don't correct the dot from your mouse clicks")
    args = parser.parse_args()
    if args.watch and args.no_record:
        parser.error("--watch is only for recording, so it can't be used with --no-record")

    broadcaster = Broadcaster()
    try:
        broadcaster.start()
    except OSError as error:
        raise SystemExit(f"Could not start the local server: {error}. Is the engine already running?")
    source = open_source(args)
    tracker = FaceTracker()
    session = GazeSession()
    session.learning = not args.no_learn
    mouse = Mouse()
    if args.watch:
        session.watching = True
        session.handle({"type": "navigate", "on": True})
        if not session.navigating:
            print("Allow Accessibility access and start again." if session.needs_access else "Calibrate first.", flush=True)
    window = None
    if not args.no_window:
        window = start("window.py")
    overlay = None  # only runs while navigating
    print("Tracking. The window opens once `npm run dev` is running in ui/. (Ctrl+C to stop)", flush=True)

    fps = 0.0
    previous = None
    last_timestamp = -1
    failures = 0
    try:
        while window is None or window.poll() is None:
            ok, frame = source.read()
            if not ok:
                failures += 1
                if failures > 30:
                    raise SystemExit("The camera stopped sending frames.")
                if args.video:
                    source.set(cv2.CAP_PROP_POS_FRAMES, 0)
                time.sleep(0.03)
                continue
            failures = 0

            while True:
                try:
                    session.handle(broadcaster.incoming.get_nowait())
                except queue.Empty:
                    break

            started = time.perf_counter()
            # MediaPipe requires every timestamp to be later than the last.
            last_timestamp = max(last_timestamp + 1, int(started * 1000))
            points, head, expressions = tracker.track(frame, last_timestamp)
            gaze = session.update(points, head, expressions, frame.shape[1] / frame.shape[0], started)
            clicked = mouse.clicked()
            if clicked:
                session.mouse_clicked(clicked, started)
            position = None if gaze is None else np.clip(gaze, 0, 1).round(4).tolist()
            if session.navigating:
                if overlay is None or overlay.poll() is not None:
                    overlay = start("overlay.py", json.dumps(session.chin), "" if args.no_record else "record",
                                    "no-graph" if args.no_graph else "", "watch" if args.watch else "", "no-zoom" if args.no_zoom else "", stdin=subprocess.PIPE, text=True)
                with contextlib.suppress(BrokenPipeError):
                    print(json.dumps({
                        "gaze": position,
                        "head": session.head,
                        "tilt": session.tilt,
                        "mouth": round(expressions.get("jawOpen", 0.0), 2),
                        "squint": session.clicker.active,
                        "click": session.click,
                        "seen": started,  # when the camera picture arrived
                        "trace": session.trace,
                    }), file=overlay.stdin, flush=True)
            elif overlay:
                with contextlib.suppress(BrokenPipeError):
                    overlay.stdin.close()  # it tidies up, then stops
                overlay = None
            tracking_ms = (time.perf_counter() - started) * 1000

            if previous is not None:
                current = 1 / (started - previous)
                fps = current if fps == 0 else fps * 0.9 + current * 0.1
            previous = started

            if broadcaster.has_clients:
                broadcaster.publish(json.dumps({
                    "version": VERSION,
                    "image": encode_preview(frame),
                    "points": np.round(points, 5).tolist(),
                    "calibrated": session.model is not None,
                    "calibration": session.result,
                    "navigating": session.navigating,
                    "watching": session.watching,
                    "squinting": session.clicker.active,
                    "canClick": session.face_learned,
                    "canSteer": session.chin is not None,
                    "needsAccess": session.needs_access,
                    "action": session.action,
                    "fps": round(fps, 1),
                    "trackingMs": round(tracking_ms, 1),
                }))
            if args.video:
                time.sleep(max(0, 1 / 30 - (time.perf_counter() - started)))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        if window:
            window.terminate()
        if overlay:
            with contextlib.suppress(BrokenPipeError):
                overlay.stdin.close()
        source.release()
        tracker.close()


if __name__ == "__main__":
    main()
