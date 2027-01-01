import math

import numpy as np

import tilt
from gaze import measure, tilt_angle
from simulation import ASPECT, person
from tilt import Tilt, navigate


def play(angle, seconds):
    """angle is a function of time. Returns every step reported."""
    head = Tilt()
    return [way for i in range(round(seconds * 30)) if (way := head.update(angle(i / 30), i / 30))]


def test_each_tilt_counts_once_in_its_direction():
    assert play(lambda t: 18 if 1 < t < 2 else -18 if 3 < t < 4 else 0, 5) == [1, -1]


def test_small_quick_or_slow_leaning_does_nothing():
    assert play(lambda t: 6 * math.sin(3 * t), 10) == []
    assert play(lambda t: 18 if 1 < t < 1.15 else 0, 3) == []
    assert play(lambda t: t, 20) == []


def test_a_held_tilt_becomes_the_new_rest():
    assert play(lambda t: 18 if t > 1 else 0, 10) == [1]


def test_leaning_to_the_right_shoulder_is_positive():
    points, head = person((0.5, 0.5), np.random.default_rng(1))
    # In the unmirrored picture, the top of the head then moves to the left.
    a = math.radians(15)
    lean = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    assert (lean @ [0, 1, 0])[0] < 0
    head[:3, :3] = head[:3, :3] @ lean
    assert 14 < tilt_angle(measure(points, head, ASPECT)) < 16


def test_presses_the_right_item_and_knows_if_it_could_work():
    def app(title, enabled):
        item = {"AXTitle": title, "AXEnabled": enabled}
        menu = {"AXChildren": [{"AXTitle": "Outdent", "AXEnabled": True}, item]}
        return {"AXMenuBar": {"AXChildren": [{}, {"AXChildren": [menu]}]}}, item

    for title, enabled, way, expected in (
        ("Back", True, -1, True), ("\u200eBack", True, -1, True), ("Go Forward", True, 1, True),
        ("Back", False, -1, False), ("Back", True, 1, False),
    ):
        tree, item = app(title, enabled)
        pressed = []
        get = lambda element, name: (tree if not isinstance(element, dict) else element).get(name)
        assert navigate(way, 1, get, lambda i: pressed.append(i) or True) == expected
        assert pressed == ([] if title == "Back" and way == 1 else [item])


def test_a_tilt_is_recorded_and_heard(monkeypatch):
    import overlay
    seen, sounds = [], []
    monkeypatch.setattr(overlay, "navigate", lambda way, pid: way < 0)
    monkeypatch.setattr(overlay, "play", sounds.append)
    recorder = type("R", (), {"write": lambda self, kind, **values: seen.append((kind, values))})()
    lookup = type("L", (), {"refresh": lambda self: None})()
    for way in (-1, 1):
        overlay.go(way, recorder, lookup)
    assert [v["worked"] for _, v in seen] == [True, False] and sounds == ["Pop", "Basso"]


def test_pushing_the_chin_left_is_not_a_tilt():
    """From a recording: every left push also leaned the head, and went back."""
    tilt, ways = Tilt(), []
    for i in range(90):
        part = max(1 - abs(i / 30 - 1.5) / 0.5, 0)
        ways.append(tilt.update(-20 * part, i / 30, (-28 * part, 0)))
        assert not tilt.active
    assert not any(ways)


def test_a_real_tilt_may_turn_the_head_a_little():
    tilt = Tilt()
    ways = [tilt.update(-20 * min(max(i / 30 - 1, 0) / 0.4, 1), i / 30, (-6 * min(max(i / 30 - 1, 0) / 0.4, 1), 0)) for i in range(75)]
    assert sum(ways) == -1
