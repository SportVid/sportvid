"""How well a set of clicked calibration points can pin down a calibration, graded like a password-strength meter while
the user annotates (docs/components/backend/calibration.md, Annotation quality).

Three measures, each with a target per level; the level is the highest whose targets are all met, so the weakest
measure decides (the hints name the ones holding it back):

- ``count``: different points on the pitch. The plain DLT needs 4, the lens solver 6.
- ``off_line``: points off the pitch line that holds the most of them (within ``LINE_TOLERANCE_M``). With all but one
  point on one line (say, along the goal line) the homography is close to singular.
- ``spread``: the share of the video frame the clicked points span (their convex hull, relative coordinates). The
  lens is fitted from the markings around the clicks, and clicks bunched in one part of the image leave the rest to
  extrapolation.

The targets come from the DSHS recordings (amateur football, GoPro HERO11, Kinexon positional ground truth): random
subsets of 4 to all of each clip's clicked keypoints, calibrated with the lens solver and scored on the ground-truth
players. Share of subsets with a solved lens and a median ground error under 0.7 m, per level reached: weak 31 %,
fair 61 %, good 96 %, strong 100 % (the 90th percentile of the error fell from 3.1 m to 0.37 m). The spread targets
are for wide-angle cameras on which the pitch fills only a band of the frame; a camera filling the frame with the
pitch reaches them more easily.
"""
from itertools import combinations
from typing import Dict, List, Sequence

import numpy as np

LEVELS = ("insufficient", "weak", "fair", "good", "strong")
# per level from "weak" on: (count, off_line, spread) that must all be met to reach it
TARGETS = (
    (4, 1, 0.0),
    (6, 2, 0.01),
    (6, 3, 0.03),
    (8, 4, 0.05),
)
LINE_TOLERANCE_M = 1.0
MEASURES = ("count", "off_line", "spread")
HINTS = {"count": "more_points", "off_line": "off_line", "spread": "spread"}


def points_off_line(pitch_m: np.ndarray, tolerance_m: float = LINE_TOLERANCE_M) -> int:
    """Points not on the line (through two of them) that holds the most of them within ``tolerance_m``."""
    n = len(pitch_m)
    if n < 3:
        return 0
    most = 2
    for i, j in combinations(range(n), 2):
        d = pitch_m[j] - pitch_m[i]
        length = float(np.hypot(*d))
        if length < 1e-9:
            continue
        normal = np.array([-d[1], d[0]]) / length
        most = max(most, int(np.sum(np.abs((pitch_m - pitch_m[i]) @ normal) <= tolerance_m)))
    return n - most


def hull_area(points: np.ndarray) -> float:
    """Area of the convex hull of 2D points (monotone chain), 0 for fewer than 3 or collinear points."""
    pts = sorted(map(tuple, np.asarray(points, dtype=np.float64)))
    if len(pts) < 3:
        return 0.0

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = np.array(lower[:-1] + upper[:-1])
    if len(hull) < 3:
        return 0.0
    x, y = hull[:, 0], hull[:, 1]
    return float(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def annotation_quality(video_rel: Sequence[Sequence[float]], pitch_m: Sequence[Sequence[float]]) -> Dict:
    """The quality of one point per different pitch position: ``video_rel`` where it was clicked (relative video
    coordinates, averaged over frames), ``pitch_m`` where it is on the pitch (metres). Returns ``level`` (0-4),
    ``label`` (``LEVELS``), ``measures`` ({count, off_line, spread}), ``next`` (the targets of the next level, None at
    the top) and ``hints`` (the measures short of them, as codes for the frontend)."""
    video = np.asarray(video_rel, dtype=np.float64).reshape(-1, 2)
    pitch = np.asarray(pitch_m, dtype=np.float64).reshape(-1, 2)
    measures = {"count": int(len(pitch)), "off_line": points_off_line(pitch), "spread": round(hull_area(video), 4)}
    level = 0
    for targets in TARGETS:
        if all(measures[m] >= t for m, t in zip(MEASURES, targets)):
            level += 1
        else:
            break
    nxt = dict(zip(MEASURES, TARGETS[level])) if level < len(TARGETS) else None
    hints: List[str] = [HINTS[m] for m in MEASURES if nxt is not None and measures[m] < nxt[m]]
    return {"level": level, "label": LEVELS[level], "max_level": len(TARGETS), "measures": measures, "next": nxt,
            "hints": hints}
