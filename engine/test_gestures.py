from gestures import EyesClosed


def run(*parts):
    """parts: (openness, seconds). Returns the actions and sounds produced."""
    sounds, actions, now = [], [], 0.0
    eyes = EyesClosed(play=sounds.append)
    for openness, seconds in parts:
        for _ in range(round(seconds * 30)):
            action = eyes.update(openness, now)
            if action:
                actions.append(action)
            now += 1 / 30
    return actions, sounds


def test_normal_blink_does_nothing():
    assert run((0.3, 2), (0.05, 0.3), (0.3, 1)) == ([], [])


def test_looking_down_does_nothing():
    assert run((0.3, 2), (0.19, 5), (0.3, 1)) == ([], [])


def test_long_close_continues():
    assert run((0.3, 2), (0.05, 2), (0.3, 1)) == (["continue"], ["Tink"])


def test_longer_close_calibrates():
    assert run((0.3, 2), (0.05, 5), (0.3, 1)) == (["calibrate"], ["Tink", "Glass"])


def test_losing_the_face_cancels():
    assert run((0.3, 2), (0.05, 2), (None, 0.5), (0.3, 1))[0] == []
