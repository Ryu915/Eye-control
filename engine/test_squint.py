import json

import numpy as np

from squint import EXPRESSIONS, SquintClicker, ExpressionModel, features


def faces(rng, count, squint=0.25, blink=0.1, smile=0.0, openness=0.3):
    level = {"eyeSquint": squint, "eyeBlink": blink, "mouthSmile": smile}
    return [
        features({n: max(0, level.get(n.removesuffix("Left").removesuffix("Right"), 0.02)
                         + rng.normal(0, 0.03)) for n in EXPRESSIONS}, openness + rng.normal(0, 0.01))
        for _ in range(count)
    ]


def learn(rng):
    relaxed = faces(rng, 200) + faces(rng, 60, blink=0.35, openness=0.22) + faces(rng, 40, 0.5, 0.2, 0.8, 0.26)
    return ExpressionModel.fit(relaxed, faces(rng, 110, squint=0.65, blink=0.4, openness=0.19))


def test_tells_squint_from_relaxed_smile_and_looking_down():
    rng = np.random.default_rng(1)
    model = learn(rng)
    model = ExpressionModel(**json.loads(json.dumps(model.to_dict())))
    rate = lambda samples: np.mean([model.score(s) > 0.5 for s in samples])
    assert rate(faces(rng, 100, squint=0.65, blink=0.4, openness=0.19)) > 0.8
    assert rate(faces(rng, 100)) < 0.02
    assert rate(faces(rng, 100, blink=0.35, openness=0.22)) < 0.05
    assert rate(faces(rng, 100, 0.5, 0.2, 0.8, 0.26)) < 0.05


def test_refuses_an_unclear_squint():
    rng = np.random.default_rng(2)
    assert ExpressionModel.fit(faces(rng, 200), faces(rng, 100, squint=0.26)) is None


def clicks(*parts):
    clicker, now, count = SquintClicker(), 0.0, 0
    for score, closed, seconds in parts:
        for _ in range(round(seconds * 30)):
            count += clicker.update(score, closed, now)
            now += 1 / 30
    return count


def test_one_squint_is_one_click():
    assert clicks((0, False, 1), (1, False, 3), (0, False, 1)) == 1
    assert clicks((0, False, 1), (1, False, 0.5), (0, False, 0.5), (1, False, 0.5)) == 2


def test_blinks_and_closed_eyes_do_not_click():
    assert clicks((0, False, 1), (1, False, 0.15), (0, False, 1)) == 0
    assert clicks((0, False, 1), (1, False, 0.1), (1, True, 2), (1, False, 0.1), (0, False, 1)) == 0


def test_tells_a_strong_squint_from_closed_eyes():
    """The user's squint is less than half as open as usual, like closed eyes."""
    rng = np.random.default_rng(3)
    relaxed = faces(rng, 200)
    squint = faces(rng, 60, 0.6, 0.35, openness=0.12) + faces(rng, 50, 0.5, 0.45, openness=0.21)
    closed = faces(rng, 90, squint=0.5, blink=0.65, openness=0.08)
    model = ExpressionModel.fit(relaxed + squint, closed)
    rate = lambda samples: np.mean([model.score(s) > 0.5 for s in samples])
    assert rate(faces(rng, 100, squint=0.5, blink=0.65, openness=0.08)) > 0.9
    assert rate(squint) < 0.05 and rate(relaxed) == 0
