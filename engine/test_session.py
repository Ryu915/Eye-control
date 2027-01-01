import json

import numpy as np
import pytest

import main
from picker import STEPS, Chin
from squint import EXPRESSIONS
from simulation import ASPECT, person

FACES = {  # squint, blink, smile, eye opening
    "relax": (0.2, 0.15, 0, 1.0), "smile": (0.4, 0.2, 0.8, 0.85),
    "squint": (0.6, 0.38, 0.1, 0.42), "close": (0.5, 0.65, 0, 0.2),
}


class Player:
    def __init__(self, session):
        self.session, self.now, self.rng = session, 0.0, np.random.default_rng(4)
        self.clicks, self.actions = 0, []

    def hold(self, pose, seconds, turn=0.0, nod=0.0):
        squint, blink, smile, opening = FACES[pose]
        for _ in range(round(seconds * 30)):
            self.now += 1 / 30
            level = {"eyeSquint": squint, "eyeBlink": blink, "mouthSmile": smile}
            faces = {n: level.get(n.removesuffix("Left").removesuffix("Right"), 0.02)
                     + self.rng.normal(0, 0.02) for n in EXPRESSIONS}
            before = self.session.action["id"]
            self.session.update(*person((0.5, 0.5), self.rng, opening=opening, turn=turn, nod=nod), faces, ASPECT, self.now)
            self.clicks += self.session.click
            if self.session.action["id"] != before:
                self.actions.append(self.session.action["kind"])


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "SAVED_MODEL", tmp_path / "calibration.json")
    monkeypatch.setattr(main, "SAVED_SAMPLES", tmp_path / "samples.json")
    monkeypatch.setattr(main, "play", lambda name: None)
    monkeypatch.setattr(main.ApplicationServices, "AXIsProcessTrustedWithOptions", lambda options: True)
    session = main.GazeSession()
    session._eyes._play = lambda name: None
    rng = np.random.default_rng(1)
    samples = [main.measure(*person((x, y), rng), ASPECT) for x in (0.1, 0.5, 0.9) for y in (0.1, 0.5, 0.9) for _ in range(20)]
    targets = [(x, y) for x in (0.1, 0.5, 0.9) for y in (0.1, 0.5, 0.9) for _ in range(20)]
    session.model = main.GazeModel.fit(samples, targets, 1)
    return session


def teach(session, player):
    session.handle({"type": "start", "id": 1})
    for pose in ("relax", "close", "relax", "squint", "smile", "close", "relax", "squint"):
        session.handle({"type": "pose", "id": 1, "pose": pose})
        player.hold(pose, 1.3)
        session.handle({"type": "pose", "id": 1, "pose": None, "was": pose})
        player.hold("relax", 0.3)
    session.handle({"type": "finishLesson", "id": 1})


def test_lesson_teaches_squint_and_closed_eyes_and_keeps_gaze(session):
    player, gaze = Player(session), session.model
    teach(session, player)
    assert session.result == {"id": 1, "lesson": True}
    assert player.actions == []  # closing your eyes in the lesson doesn't cancel it
    assert session.model is gaze and session.face_learned and session.navigating
    saved = json.loads(main.SAVED_MODEL.read_text())
    assert saved["squint"] and saved["closed"]


def test_a_long_strong_squint_clicks_and_never_exits(session):
    player = Player(session)
    teach(session, player)
    session.navigating = True
    player.hold("relax", 1)
    player.hold("squint", 3)
    player.hold("relax", 1)
    assert player.clicks == 1 and session.navigating and player.actions == []


def test_closing_eyes_exits_without_clicking(session):
    player = Player(session)
    teach(session, player)
    session.navigating = True
    player.hold("relax", 1)
    player.hold("close", 2)
    player.hold("relax", 1)
    assert player.clicks == 0 and not session.navigating


def test_an_unclear_lesson_explains_itself(session, monkeypatch):
    monkeypatch.setitem(FACES, "close", FACES["squint"])
    teach(session, Player(session))
    assert "too alike" in session.result["error"] and not session.face_learned


# Simulated radians (turn, nod) as this person moves: "up" is small and slants sideways.
CHIN = {"center": (0, 0), "up": (0.03, 0.05), "down": (0, -0.16), "left": (0.12, 0.02), "right": (-0.12, 0.02)}


def teach_chin(session, player, moves=CHIN):
    session.handle({"type": "start", "id": 2})
    for name in ("up", "down", "left", "right") * 2:
        for pose in ("center", name):
            session.handle({"type": "pose", "id": 2, "pose": f"chin {pose}"})
            player.hold("relax", 1, *moves[pose])
            session.handle({"type": "pose", "id": 2, "pose": None, "was": f"chin {pose}"})
    session.handle({"type": "finishLesson", "id": 2})


def test_chin_lesson_learns_your_own_directions(session):
    player = Player(session)
    teach(session, player)
    squint = session.squint
    teach_chin(session, player)
    assert session.result == {"id": 2, "lesson": True} and session.squint is squint
    assert main.load_models()[3] == session.chin and set(session.chin) == {"up", "down", "left", "right"}

    chin = Chin(session.chin)
    for name, step in STEPS.items():
        steps = []
        for i in range(90):
            session.head = None
            player.hold("relax", 1 / 30, *CHIN[name if 45 <= i < 60 else "center"])
            steps.append(chin.update(*session.head, player.now))
        assert [s for s in steps if s] == [step], name


def test_chin_lesson_explains_what_went_wrong(session):
    player = Player(session)
    teach_chin(session, player, {**CHIN, "up": (0, 0.005)})
    assert "“up”" in session.result["error"] and session.chin is None
    teach_chin(session, player, {**CHIN, "up": CHIN["down"]})
    assert "same way" in session.result["error"] and session.chin is None


def test_old_calibrations_without_a_chin_still_load(session):
    player = Player(session)
    teach(session, player)
    assert main.load_models()[3] is None and session.navigating


def test_details_for_the_recorder_can_be_sent(session):
    player = Player(session)
    teach(session, player)
    player.hold("squint", 0.5)
    trace = json.loads(json.dumps(session.trace))
    assert trace["held"] == "squint" and trace["squintScore"] > 0.5 and len(trace["raw"]) == 2
