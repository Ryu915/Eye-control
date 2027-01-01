from recorder import Recorder
from report import load, misses, summarize_watched, would_have
from targets import Target
from watch import COUNTED, Watcher

START = {"t": 0, "kind": "start", "screen": [1000, 1000], "pushes": None}


class Mac:
    """Stands in for macOS: how often each thing happened, and where the mouse is."""

    def __init__(self):
        self.counts, self.at = dict.fromkeys(COUNTED, 5), (10, 20)


def frame(t, **extra):
    return {"t": t, "kind": "frame", "gaze": [0.5, 0.5], "head": [0, 0], "tilt": 0, "mouth": 0,
            "squint": False, "click": False, "held": None, **extra}


def test_writes_clicks_and_that_you_typed_but_never_what(tmp_path, monkeypatch):
    mac, recorder = Mac(), Recorder(tmp_path)
    button = Target("secret title", "AXButton", 0, 0, 30, 40)
    watcher = Watcher(recorder, lambda x, y: button, mac.counts.get, lambda: mac.at)
    monkeypatch.setattr("watch.threading.Thread", lambda target, args, daemon: type("Now", (), {"start": lambda self: target(*args)})())
    watcher.check(10)
    mac.counts["click"] += 1
    watcher.check(10.02)
    for i in range(20):
        mac.counts["typing"] += 1
        watcher.check(10.1 + i / 60)
    rows = [{k: v for k, v in row.items() if k != "t"} for row in load(recorder.path)]
    assert rows == [
        {"kind": "mouse", "value": [10, 20]},
        {"kind": "mouseClick", "button": "left", "at": [10, 20]},
        {"kind": "clicked", "at": [10, 20], "on": ["AXButton", 0, 0, 30, 40]},
        {"kind": "typing"},
    ]


def test_measures_how_far_the_dot_was_from_the_mouse_click():
    rows = [START, *(frame(i / 30) for i in range(30)), {"t": 1, "kind": "mouseClick", "button": "left", "at": [450, 480]},
            {"t": 1.1, "kind": "mouseClick", "button": "left", "at": [-300, 480]}]
    assert misses(rows) == [((450, 480), (50, 20))]
    assert "typically 1.1 cm" in "\n".join(summarize_watched(rows))


def test_counts_gestures_that_would_have_gone_off():
    push = lambda t: [8 if 2 < t < 2.3 else 0, 0]
    rows = [START, *(frame(i / 30, head=push(i / 30), click=i == 20) for i in range(150))]
    found = would_have(rows)
    assert found["click"] == 1 and found["chin step"] == 1 and not found["back or forward"] and not found["scroll"]


def test_the_overlay_only_looks_on(monkeypatch):
    """Nothing that clicks, scrolls, goes back or draws may start in watch-only mode."""
    import overlay
    started = []
    class Stop(Exception): pass
    class Fake:
        def __getattr__(self, name): return lambda *args, **values: Fake()
        def __call__(self, *args): return Fake()
    app, window = Fake(), Fake()
    def run(): raise Stop
    app.run = run
    window.orderFrontRegardless = lambda: started.append("window")
    monkeypatch.setattr(overlay, "NSApplication", type("A", (), {"sharedApplication": staticmethod(lambda: app)}))
    monkeypatch.setattr(overlay, "make_window", lambda frame: (window, Fake()))
    monkeypatch.setattr(overlay, "Recorder", lambda folder: started.append(folder) or Fake())
    monkeypatch.setattr(overlay.signal, "signal", lambda *args: None)
    monkeypatch.setattr(overlay.threading, "Thread", lambda target, args, daemon: started.append(target) or Fake())
    monkeypatch.setattr(overlay.sys, "argv", ["overlay.py", "null", "record", "", "watch"])
    try:
        overlay.main()
    except Stop:
        pass
    assert started == [overlay.WATCHED, overlay.read_gaze, overlay.watch_window, overlay.watch]
