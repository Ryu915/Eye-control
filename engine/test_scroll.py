import pytest

from picker import Picker
from scroll import ScrollGesture
from targets import Target, front_window

SCREEN = (1512, 982)
BOTTOM, MIDDLE, TOP = 940, 500, 40


def play(gesture, gaze_y, mouth, seconds, start=0.0):
    """gaze_y and mouth can be functions of time. Returns every scroll that happened."""
    at = lambda value, t: value(t) if callable(value) else value
    steps = [i / 30 for i in range(round(seconds * 30))]
    amounts = (gesture.update(at(gaze_y, t), at(mouth, t), start + t) for t in steps)
    return [a for a in amounts if a]


def opened(begin, end):
    return lambda t: 0.6 if begin < t < end else 0.03


@pytest.mark.parametrize("gaze_y, sign", [(BOTTOM, 1), (TOP, -1), (794, 1)])
def test_an_open_mouth_scrolls_towards_where_you_look_until_it_closes(gaze_y, sign):
    gesture = ScrollGesture(SCREEN[1])
    amounts = play(gesture, gaze_y, opened(1, 3), 5)
    assert all(a * sign > 0 for a in amounts)
    assert 44 <= len(amounts) <= 46  # 1.5 seconds: the 2 minus the hold
    assert 0.6 < abs(sum(amounts)) < 1.2 and abs(amounts[-1]) > abs(amounts[0])
    assert gesture.direction == 0


def test_an_open_mouth_in_the_middle_does_nothing():
    later_down = lambda t: MIDDLE if t < 2 else BOTTOM  # looking down only afterwards
    for gaze_y in (MIDDLE, later_down):
        assert play(ScrollGesture(SCREEN[1]), gaze_y, opened(1, 4), 5) == []


def test_talking_at_the_bottom_does_not_scroll():
    talking = lambda t: 0.45 if t % 0.5 < 0.3 else 0.08
    assert play(ScrollGesture(SCREEN[1]), BOTTOM, talking, 10) == []


def test_once_scrolling_your_eyes_are_free():
    gaze_y = lambda t: BOTTOM if t < 2 else TOP
    amounts = play(ScrollGesture(SCREEN[1]), gaze_y, opened(1, 4), 5)
    assert len(amounts) > 70 and min(amounts) > 0


def test_after_a_cancel_the_mouth_must_close_first():
    gesture = ScrollGesture(SCREEN[1])
    assert play(gesture, BOTTOM, 0.03, 1) == [] and play(gesture, BOTTOM, 0.6, 1, start=1)
    gesture.cancel()
    assert play(gesture, BOTTOM, 0.6, 2, start=2) == [] and gesture.direction == 0
    assert play(gesture, BOTTOM, 0.03, 1.2, start=4) == [] and play(gesture, BOTTOM, 0.6, 1, start=5.2)


def test_box_follows_your_eyes_where_there_is_nothing_to_choose():
    picker = Picker(*SCREEN)
    for i, gaze in enumerate([(300, 300)] * 10 + [(900, 700)] * 10 + [(1511, 981)] * 10):
        picker.look(*gaze, i / 30)
        assert picker.pick([], gaze, (0, 0), i / 30) is None
        assert picker.spot.contains(*gaze)
    before = picker.spot
    picker.pick([], (1500, 970), (0, 0), 2)
    assert picker.spot == before  # small eye movements don't shake it


def test_a_far_component_does_not_pull_the_box_away_from_your_eyes():
    picker, button = Picker(*SCREEN), Target("b", "AXButton", 500, 300, 24, 24)
    for i in range(20):
        picker.look(300, 300, i / 30)
        assert picker.pick([button], (300, 300), (0, 0), i / 30) is None


def window(app, x, y, width, height, layer=0):
    return {"kCGWindowLayer": layer, "kCGWindowOwnerPID": app,
            "kCGWindowBounds": {"X": x, "Y": y, "Width": width, "Height": height}}


def test_front_window_is_the_active_apps_visible_one():
    listed = [window(9, 0, 0, 1512, 33, layer=24), window(2, 50, 50, 600, 400),
              window(1, 1451, 33, 1512, 949), window(1, 1000, 100, 800, 700), window(1, 0, 33, 1512, 949)]
    assert front_window(listed, 1, SCREEN) == (1000, 100, 512, 700)
    assert front_window(listed, 7, SCREEN) == (50, 50, 600, 400)
    assert front_window([], 1, SCREEN) is None


def test_a_small_comfortable_opening_is_enough():
    """From a recording, where scrolling used to stop right after it started."""
    mouth = lambda t: 0.03 if t < 1 or t > 2.5 else 0.33 if t < 1.3 else 0.17
    assert len(play(ScrollGesture(SCREEN[1]), TOP, mouth, 4)) >= 28
