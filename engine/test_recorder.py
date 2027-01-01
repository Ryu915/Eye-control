import json

from recorder import KEEP, Recorder, describe
from report import load, summarize, there_and_back, wander
from targets import Target

SCREEN = (1000, 1000)


def test_records_changes_once_and_never_keeps_the_element(tmp_path):
    recorder = Recorder(tmp_path)
    button = Target("secret title", "AXButton", 1.2, 2, 30, 40)
    for _ in range(3):
        recorder.change("box", describe(button))
    recorder.change("box", None)
    rows = load(recorder.path)
    assert [r["value"] for r in rows] == [["AXButton", 1, 2, 30, 40], None]
    assert "secret" not in recorder.path.read_text()


def test_only_deletes_the_oldest_sessions(tmp_path):
    for i in range(KEEP + 3):
        (tmp_path / f"2020-01-{i + 1:02}.jsonl").write_text("")
    Recorder(tmp_path)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert len(left) == KEEP and left[0] == "2020-01-05.jsonl"


def frame(t, gaze, **extra):
    return {"t": t, "kind": "frame", "gaze": gaze, "squint": False, "delay": 20, "held": None, **extra}


def test_wander_ignores_looking_elsewhere():
    frames = [frame(i / 30, [0.5 + 0.01 * (i % 2), 0.5]) for i in range(60)]
    frames += [frame(2 + i / 30, [0.9, 0.1]) for i in range(60)]
    assert 1 < wander(frames, SCREEN) < 6


def test_report_finds_failed_clicks_undone_pushes_and_flicker(tmp_path):
    a, b = ["AXButton", 0, 0, 9, 9], ["AXButton", 50, 0, 9, 9]
    boxes = [{"t": t, "kind": "box", "value": v} for t, v in ((1, a), (2, b), (2.4, a), (9, b))]
    assert there_and_back(boxes) == [2.4]
    rows = [
        {"t": 0, "kind": "start", "screen": SCREEN, "pushes": None},
        *(frame(i / 30, [0.5, 0.5], squint=30 < i < 40) for i in range(90)), *boxes,
        {"t": 2, "kind": "push", "step": [1, 0], "start": a, "end": b},
        {"t": 2.4, "kind": "push", "step": [-1, 0], "start": b, "end": a},
        {"t": 3, "kind": "click", "worked": False, "target": a, "gaze": [1, 1]},
    ]
    path = tmp_path / "s.jsonl"
    path.write_text("\n".join(map(json.dumps, rows)) + '\n{"cut')
    text = "\n".join(summarize(load(path)))
    assert "Squints: 1, clicks: 1, clicks that failed: 1" in text
    assert "opposite push: 1" in text and "straight back: 1" in text
