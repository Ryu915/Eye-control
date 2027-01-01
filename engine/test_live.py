import numpy as np
import pytest

from gaze import GazeModel
from live import FEWEST_CLICKS, LiveCorrection


@pytest.fixture
def model():
    random = np.random.default_rng(0)
    return GazeModel.fit(random.normal(0, 0.1, (60, 6)), random.random((60, 2)), 1)


def work(correction, bend, clicks, start=0.0, seed=1, odd=0.0):
    """Click around while the dot is off by bend. Returns how far off the corrected dot was."""
    random, misses = np.random.default_rng(seed), []
    for i in range(clicks):
        now, eyes = start + 2 * i, random.uniform(0.05, 0.95, 2)
        dot = bend(eyes) + random.normal(0, 0.01, 2)
        for frame in range(10):
            correction.look(dot, now + frame / 30)
        misses.append(np.linalg.norm(correction.correct(dot) - eyes))
        correction.click(random.random(2) if random.random() < odd else eyes, now + 0.3)
    return misses


stretched = lambda eyes: 0.5 + 1.3 * (eyes - 0.5) + [0, 0.08]
right = lambda eyes: eyes


def test_learns_a_stretched_dot_even_with_some_odd_clicks(model, tmp_path):
    misses = work(LiveCorrection(model, tmp_path / "live.json"), stretched, 60, odd=0.2)
    assert np.median(misses[30:]) < 0.4 * np.median(misses[:5])


def test_changes_nothing_before_it_has_enough_clicks(model, tmp_path):
    correction = LiveCorrection(model, tmp_path / "live.json")
    work(correction, stretched, FEWEST_CLICKS)
    assert not correction.helping and np.allclose(correction.correct([0.2, 0.3]), [0.2, 0.3])


def test_adapts_when_you_move_and_then_stops_when_it_no_longer_helps(model, tmp_path):
    correction = LiveCorrection(model, tmp_path / "live.json")
    work(correction, stretched, 60)
    misses = work(correction, lambda eyes: eyes - [0.12, 0], 80, start=1000)
    assert np.median(misses[-20:]) < 0.05
    misses = work(correction, right, 80, start=2000)
    assert np.median(misses[-20:]) < 0.04


def test_is_kept_for_next_time_but_not_for_a_new_calibration(model, tmp_path):
    path = tmp_path / "live.json"
    work(LiveCorrection(model, path), stretched, 30)
    again = LiveCorrection(model, path)
    assert again.clicks == 30 and again.helping
    other = GazeModel.fit(np.random.default_rng(5).normal(0, 0.1, (60, 6)), np.random.default_rng(6).random((60, 2)), 1)
    assert LiveCorrection(other, path).clicks == 0
    path.write_text("{broken")
    assert LiveCorrection(model, path).clicks == 0


def test_a_double_click_is_one_lesson_and_closed_eyes_are_none(model, tmp_path):
    correction = LiveCorrection(model, tmp_path / "live.json")
    for frame in range(10):
        correction.look([0.5, 0.5], frame / 30)
    assert correction.click([0.4, 0.4], 0.3) and not correction.click([0.4, 0.4], 0.5)
    assert not correction.click([0.4, 0.4], 5)  # no recent looks


def test_never_learns_from_its_own_squint_clicks(model, tmp_path, monkeypatch):
    import main
    monkeypatch.setattr(main, "load_models", lambda: (model, None, None, None))
    monkeypatch.setattr(main, "LiveCorrection", lambda model: LiveCorrection(model, tmp_path / "live.json"))
    session = main.GazeSession()
    session.navigating, session._own_click = True, 10.0
    for frame in range(10):
        session.live.look([0.5, 0.5], 10 + frame / 30)
    session.mouse_clicked((0.4, 0.4), 10.3)
    assert session.live.clicks == 0
    session._own_click = 0
    session.mouse_clicked((0.4, 0.4), 10.3)
    assert session.live.clicks == 1
