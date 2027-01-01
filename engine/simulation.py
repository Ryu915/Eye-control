"""A simulated person in 3D, for tests: we know exactly where they look.

Centimeters, with the camera at (0, 0, 0), x to the right in the camera
picture, y up, and the person at negative z. The screen hangs below the camera.
"""
import numpy as np

from gaze import EYES

SCREEN = np.array([30.0, 19.0])
ASPECT = 16 / 9
FOCAL = 0.75  # picture widths


def rotate(turn, nod):
    ct, st, cn, sn = np.cos(turn), np.sin(turn), np.cos(nod), np.sin(nod)
    return (
        np.array([[ct, 0, st], [0, 1, 0], [-st, 0, ct]])
        @ np.array([[1, 0, 0], [0, cn, -sn], [0, sn, cn]])
    )


def project(point):
    return np.array([0.5 + FOCAL * point[0] / -point[2], 0.5 - FOCAL * ASPECT * point[1] / -point[2]])


def person(gaze, rng, position=(0, -5, -55), turn=0.0, nod=0.0, noise=0.00015, opening=1.0):
    """Return (points, head) for someone looking at a screen fraction."""
    position, rotation = np.array(position, dtype=float), rotate(turn, nod)
    # Your right is the left side of the camera picture.
    spot = np.array([(0.5 - gaze[0]) * SCREEN[0], -gaze[1] * SCREEN[1], 0])
    points = np.full((478, 2), 0.5)
    for (left, right, top, bottom, iris), side in zip(EYES, (-3.2, 3.2)):
        center = position + rotation @ [side, 0, 0]
        direction = (spot - center) / np.linalg.norm(spot - center)
        place = lambda *offset: project(center + rotation @ np.array(offset))
        points[left], points[right] = place(-1.5, 0, 0.9), place(1.5, 0, 0.9)
        lid = opening * (0.45 - 0.15 * gaze[1])
        points[top], points[bottom] = place(0, lid, 1.1), place(0, -lid, 1.1)
        points[iris] = project(center + 1.1 * direction)
    head = np.eye(4)
    head[:3, :3], head[:3, 3] = rotation, position + rng.normal(0, 0.05, 3)
    return (points + rng.normal(0, noise, points.shape)).tolist(), head
