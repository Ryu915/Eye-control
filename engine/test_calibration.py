import json

import numpy as np
import pytest

from calibration import Calibration, CalibrationError
from gaze import Blink, GazeModel, Smoother, measure
from simulation import ASPECT, SCREEN, person
from squint import EXPRESSIONS, features

LEARN = [(x, y) for y in (0.08, 0.5, 0.92) for x in (0.08, 0.5, 0.92)]
TEST = [(0.3, 0.3), (0.75, 0.72), (0.7, 0.28), (0.25, 0.75), (0.5, 0.62)]
FACE = features({}, 0.3)


def calibrate(frames=30, blink_every=0, test=TEST):
    """The person slowly slouches 2 cm during calibration, as real people do."""
    rng = np.random.default_rng(1)
    calibration = Calibration(1)
    plan = [(d, False, False) for d in LEARN] + [(d, True, False) for d in test]
    plan += [((0.5, 0.5), False, True), ((0.2, 0.25), False, True), ((0.8, 0.75), False, True)]
    plan += [((0.7, 0.35), True, True), ((0.35, 0.6), True, True)]
    for n, (dot, is_test, moving) in enumerate(plan):
        calibration.show_dot(*dot, is_test, moving)
        count = frames * (5 if moving else 1)
        for i, angle in enumerate(np.linspace(0, 4 * np.pi, count)):
            turn, nod = (0.12 * np.cos(angle), 0.08 * np.sin(angle)) if moving else (0, 0)
            closed = blink_every and i % blink_every == 0
            points, head = person(
                dot, rng, (0, -5 - 2 * n / len(plan), -55), turn, nod, opening=0.2 if closed else 1
            )
            calibration.add(measure(points, head, ASPECT), FACE)
        calibration.hide_dot()
    return calibration.finish(SCREEN)


@pytest.fixture(scope="module")
def calibrated():
    return calibrate()


def miss(model, position, dots=TEST, turn=0.0, nod=0.0):
    rng = np.random.default_rng(5)
    misses = []
    for dot in dots:
        samples = [measure(*person(dot, rng, position, turn, nod), ASPECT) for _ in range(20)]
        misses.append(np.linalg.norm((model.predict(samples).mean(axis=0) - dot) * SCREEN))
    return np.mean(misses)


def test_learns_where_the_person_looks(calibrated):
    _, report = calibrated
    assert report["missCm"] < 1.2
    assert report["movingCm"] < 2.5


@pytest.mark.parametrize("position", [
    (0, -2, -55), (0, -9, -55), (3, -5, -55), (-3, -5, -55), (0, -5, -50), (0, -5, -60),
])
def test_survives_sitting_differently(calibrated, position):
    assert miss(calibrated[0], position) < 2.5


def test_reaches_the_whole_screen(calibrated):
    model, _ = calibrated
    rng = np.random.default_rng(6)
    for y in (0.05, 0.25, 0.5, 0.75, 0.95):
        sample = measure(*person((0.5, y), rng), ASPECT)
        assert model.predict(sample)[0][1] == pytest.approx(y, abs=0.12)


def test_ignores_blinks():
    assert calibrate(blink_every=6)[1]["missCm"] < 1.2


def test_detects_blink_after_calibration(calibrated):
    model, _ = calibrated
    rng = np.random.default_rng(2)
    assert model.is_blink(measure(*person((0.5, 0.5), rng, opening=0.2), ASPECT))
    assert not model.is_blink(measure(*person((0.5, 1.0), rng), ASPECT))


def test_explains_missing_eyes():
    with pytest.raises(CalibrationError, match="weren't clearly visible"):
        calibrate(frames=1)


def test_rejects_calibration_without_test_dots():
    with pytest.raises(CalibrationError):
        calibrate(test=[])


def test_saved_model_gives_same_answer(calibrated):
    model, _ = calibrated
    loaded = GazeModel(**json.loads(json.dumps(model.to_dict())))
    sample = measure(*person((0.2, 0.8), np.random.default_rng(3)), ASPECT)
    np.testing.assert_allclose(loaded.predict(sample), model.predict(sample))


def test_smoother_is_steady_but_still_jumps():
    rng = np.random.default_rng(7)
    smooth, still, jump = Smoother(), [], []
    for i in range(150):
        still.append(smooth(np.array([0.3, 0.3]) + rng.normal(0, 0.03, 2), i / 30))
    for i in range(150, 180):
        jump.append(smooth(np.array([0.8, 0.7]) + rng.normal(0, 0.03, 2), i / 30))
    assert np.std(still[60:], axis=0).max() < 0.012
    assert np.linalg.norm(jump[12] - [0.8, 0.7]) < 0.08  # there within 0.4 s


def test_head_angles_match_the_persons_directions():
    from gaze import head_angles
    rng = np.random.default_rng(8)
    rest = head_angles(measure(*person((0.5, 0.5), rng), ASPECT))
    # In the simulation, a positive turn points the face to the person's left.
    left = head_angles(measure(*person((0.5, 0.5), rng, turn=0.05), ASPECT))
    down = head_angles(measure(*person((0.5, 0.5), rng, nod=0.05), ASPECT))
    assert left[0] - rest[0] == pytest.approx(-2.9, abs=0.3)
    assert down[1] - rest[1] == pytest.approx(2.9, abs=0.3)


def blinks(levels):
    blink = Blink()
    return [blink.update(level, 0.31, i / 30) for i, level in enumerate(levels)]


def test_half_blink_is_held_until_the_lids_settle():
    # Eye openness from a real blink that threw the dot 600 points down.
    real = [.34, .34, .35, .35, .34, .25, .20, .18, .19, .21, .25, .28, .31, .32, .33, .34, .34, .35, .35, .35, .35]
    held = blinks(real)
    assert not any(held[:5]) and all(held[5:13]) and not held[-1]


def test_looking_down_is_not_stuck_as_a_blink():
    held = blinks([0.36] * 10 + [0.32, 0.29] + [0.27] * 30)
    assert not any(held[20:])
    assert not any(blinks([0.31, 0.305, 0.315] * 20))


def test_an_older_saved_model_is_learned_again_from_its_dots(tmp_path, monkeypatch):
    import main
    rng, dots = np.random.default_rng(3), []
    for x, y in LEARN + [(0.3, 0.7), (0.7, 0.3)]:
        samples = [measure(*person((x, y), rng), ASPECT).tolist() for _ in range(30)]
        dots.append({"x": x, "y": y, "test": False, "moving": False, "samples": samples})
    old = GazeModel.fit(np.vstack([d["samples"] for d in dots]), [[d["x"], d["y"]] for d in dots for _ in range(30)], 1).to_dict()
    old["term_means"], old["weights"] = old["term_means"][:9], old["weights"][:9]
    del old["limits"]
    monkeypatch.setattr(main, "SAVED_MODEL", tmp_path / "calibration.json")
    monkeypatch.setattr(main, "SAVED_SAMPLES", tmp_path / "samples.json")
    main.SAVED_MODEL.write_text(json.dumps({"version": main.MODEL_VERSION, "gaze": old}))
    main.SAVED_SAMPLES.write_text(json.dumps({"dots": dots}))
    gaze = main.load_models()[0]
    assert not gaze.outdated and miss(gaze, (0, -5, -55), dots=LEARN) < 1.5
