"""Sums up a recorded session. Run with: uv run python report.py [file]"""
import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import median

from picker import Chin
from recorder import SESSIONS, WATCHED
from scroll import ScrollGesture
from tilt import Tilt

STILL_SECONDS = 1.0   # the gaze counts as resting if it stays near one place this long
STILL_POINTS = 80
RETURN_SECONDS = 1.5  # a box back where it was this soon probably moved by mistake
LOOK_SECONDS = 0.4    # where you looked this long before a mouse click counts as looking at it
POINTS_PER_CM = 50
NAMES = {(-1, 0): "left", (1, 0): "right", (0, -1): "up", (0, 1): "down"}


def load(path):
    lines = Path(path).read_text().splitlines()
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass  # the last line can be cut short
    return rows


def wander(frames, screen):
    """Typical distance from the middle, in points, while the gaze rests."""
    distances, group = [], []

    def close():
        if group and group[-1][0] - group[0][0] >= STILL_SECONDS:
            middle = [median(axis) for axis in zip(*(p for _, p in group))]
            distances.extend(math.dist(p, middle) for _, p in group)

    for frame in frames:
        point = frame["gaze"] and [a * b for a, b in zip(frame["gaze"], screen)]
        if point is None or (group and math.dist(point, group[0][1]) > STILL_POINTS):
            close()
            group = []
        if point:
            group.append((frame["t"], point))
    close()
    return sum(distances) / len(distances) if distances else None


def there_and_back(boxes):
    """Times when a component's box moved away and came straight back."""
    times = []
    for first, away, back in zip(boxes, boxes[1:], boxes[2:]):
        if first["value"] and away["value"] and first["value"] == back["value"] \
                and "spot" not in (first["value"][0], away["value"][0]) and back["t"] - away["t"] < RETURN_SECONDS:
            times.append(back["t"])
    return times


def summarize(rows):
    kinds = {}
    for row in rows:
        kinds.setdefault(row["kind"], []).append(row)
    frames = kinds.get("frame", [])
    if len(frames) < 2:
        return ["Too short to say anything."]
    screen = kinds["start"][0]["screen"]
    seconds = frames[-1]["t"] - frames[0]["t"]
    delays = sorted(f["delay"] for f in frames)
    held = Counter(f.get("held") for f in frames)
    still = wander(frames, screen)
    clicks, pushes = kinds.get("click", []), kinds.get("push", [])
    directions = Counter(NAMES[tuple(p["step"])] for p in pushes)
    stuck = Counter(NAMES[tuple(p["step"])] for p in pushes if p["start"] == p["end"])
    undone = sum(
        b["t"] - a["t"] < RETURN_SECONDS and [-n for n in a["step"]] == b["step"] for a, b in zip(pushes, pushes[1:])
    )
    squints = sum(b["squint"] and not a["squint"] for a, b in zip(frames, frames[1:]))
    back = there_and_back(kinds.get("box", []))
    share = lambda name: f"{held[name] / len(frames):.0%}"
    lines = [
        f"Length: {seconds:.0f} s, {(len(frames) - 1) / max(seconds, 0.001):.0f} frames per second",
        f"Camera picture to overlay: usually {median(delays):.0f} ms, slowest 5% over {delays[int(len(delays) * 0.95)]} ms",
        f"No face or gaze: {sum(f['gaze'] is None for f in frames) / len(frames):.0%} of the time",
        f"Dot held still for: blinks {share('blink')}, squints {share('squint')}, closed eyes {share('closed')}",
        "Dot wander while looking at one place: " + ("not enough still moments" if still is None else f"{still:.0f} points"),
        f"Squints: {squints}, clicks: {len(clicks)}, clicks that failed: {sum(not c['worked'] for c in clicks)}",
        f"Clicks on an empty spot: {sum(bool(c['target']) and c['target'][0] == 'spot' for c in clicks)}",
        "Chin pushes: " + (", ".join(f"{n} {directions[n]} ({stuck[n]} moved nothing)" for n in directions) or "none"),
        f"Pushes undone right away by the opposite push: {undone}",
        f"Choices changed by your eyes: {len(kinds.get('guess', []))}, "
        f"typically {median([g['likely'][0][1] for g in kinds.get('guess', [])] or [0]):.0%} sure",
        f"Gray area moves: {sum(a['value'] is not None for a in kinds.get('area', []))}",
        f"Box jumped away and straight back: {len(back)}" + (f", at {', '.join(f'{t:.0f}' for t in back[:10])} s" if back else ""),
        f"Head tilts: {sum(k['way'] < 0 for k in kinds.get('tilt', []))} back, {sum(k['way'] > 0 for k in kinds.get('tilt', []))} forward, "
        f"{sum(not k['worked'] for k in kinds.get('tilt', []))} with nowhere to go",
        f"Enlarged view: opened {len(kinds.get('viewOpened', []))} times; closed by "
        + (", ".join(f"{why} {n}" for why, n in Counter(c["why"] for c in kinds.get("viewClosed", [])).items()) or "nothing"),
        f"Scrolls: {len(kinds.get('scroll', []))}",
        f"Apps: {', '.join(dict.fromkeys(a['value'] for a in kinds.get('app', []) if a['value'])) or 'none'}",
    ]
    return lines


def misses(rows):
    """For each mouse click: (click position, how far right and below it the dot was), in points."""
    start = next(r for r in rows if r["kind"] == "start")
    width, height = start["screen"]
    found, recent = [], []
    for row in rows:
        if row["kind"] == "frame" and row["gaze"] and not row.get("held"):
            recent.append((row["t"], row["gaze"][0] * width, row["gaze"][1] * height))
        elif row["kind"] == "mouseClick":
            recent = [r for r in recent if row["t"] - r[0] <= LOOK_SECONDS]
            x, y = row["at"]
            if len(recent) >= 5 and 0 <= x < width and 0 <= y < height:  # not on another screen
                found.append(((x, y), (median(r[1] for r in recent) - x, median(r[2] for r in recent) - y)))
    return found


def would_have(rows):
    """What the gestures would have done if they'd been on: a Counter."""
    start = next(r for r in rows if r["kind"] == "start")
    chin, tilt, mouth = Chin(start["pushes"]), Tilt(), ScrollGesture(start["screen"][1])
    found, scrolling, last = Counter(), 0, None
    for row in rows:
        if row["kind"] != "frame":
            continue
        now = row["t"]
        if last is not None and now - last > 1:  # you were away
            chin, tilt, mouth, scrolling = Chin(start["pushes"]), Tilt(), ScrollGesture(start["screen"][1]), 0
        last = now
        found["click"] += row["click"]
        found["back or forward"] += bool(tilt.update(row["tilt"], now, row["head"]))
        found["chin step"] += bool(not row["squint"] and chin.update(*row["head"], now))
        if row["gaze"] and not row["squint"]:
            mouth.update(row["gaze"][1] * start["screen"][1], row["mouth"], now)
            found["scroll"] += bool(mouth.direction and not scrolling)
            scrolling = mouth.direction
        else:
            mouth.cancel()
    return found


def summarize_watched(rows):
    frames = [r for r in rows if r["kind"] == "frame"]
    if len(frames) < 2:
        return ["Too short to say anything."]
    minutes = len(frames) / 30 / 60
    found, screen = misses(rows), rows[0]["screen"]
    lines = [f"Watched only: {minutes:.0f} minutes with your face in view, {len(found)} mouse clicks to learn from"]
    if found:
        sizes = [math.hypot(*miss) / POINTS_PER_CM for _, miss in found]
        lines.append(f"Dot to mouse click: typically {median(sizes):.1f} cm")
        for name, low, high in (("left", 0, 1), ("middle", 1, 2), ("right", 2, 3)):
            for level, top, bottom in (("top", 0, 1), ("middle", 1, 2), ("bottom", 2, 3)):
                here = [miss for (x, y), miss in found
                        if low <= 3 * x / screen[0] < high and top <= 3 * y / screen[1] < bottom]
                if here:
                    right, down = (median(m[i] for m in here) / POINTS_PER_CM for i in (0, 1))
                    lines.append(f"  {level} {name}: {len(here)} clicks, dot {abs(right):.1f} cm {'right' if right > 0 else 'left'}, "
                                 f"{abs(down):.1f} cm {'low' if down > 0 else 'high'}")
    learned = [f["live"] for f in frames if "live" in f]
    if learned:
        lines.append(f"Live calibration: on {sum(map(bool, learned)) / len(learned):.0%} of the time, now from {learned[-1]} clicks")
    mistakes = would_have(rows)
    lines.append("Gestures that would have gone off by mistake, per minute: "
                 + ", ".join(f"{name} {mistakes[name] / max(minutes, 0.01):.1f}" for name in ("click", "chin step", "back or forward", "scroll")))
    return lines


def main():
    files = sorted([*SESSIONS.glob("*.jsonl"), *WATCHED.glob("*.jsonl")], key=lambda path: path.name)
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else files[-1] if files else None
    if path is None:
        raise SystemExit("No sessions yet. One is recorded each time highlighting runs.")
    rows = load(path)
    watched = path.parent.name == WATCHED.name
    print(path.name, *(summarize_watched if watched else summarize)(rows), sep="\n")


if __name__ == "__main__":
    main()
