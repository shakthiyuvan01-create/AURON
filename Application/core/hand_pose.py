"""Hand pose from MediaPipe landmarks, for driving 3D Studio objects."""
import math
from typing import Iterable, Optional



# ── 3D Studio hand pose ────────────────────────────────────────────────────
# Landmark ids (MediaPipe Hands): 0 wrist, 4 thumb tip, 8 index tip,
# finger (pip, tip) pairs below, 5/9/13/17 the knuckles across the palm.
_FINGERS = ((6, 8), (10, 12), (14, 16), (18, 20))
_PALM = (0, 5, 9, 13, 17)
PINCH_ON = 0.32    # thumb-index gap / hand size that starts a pinch
PINCH_OFF = 0.48   # ...and the larger gap that ends it (hysteresis, no flicker)


def _xy(p) -> tuple[float, float]:
    if hasattr(p, "x"):
        return float(p.x), float(p.y)
    return float(p[0]), float(p[1])


def hand_pose(landmarks, was_pinching: bool = False) -> Optional[dict]:
    """One hand's pose for driving 3D objects, or None without 21 landmarks.

    Everything is measured relative to the hand's own size, so it works the
    same near and far from the camera and at any wrist angle:
      x, y   palm centre in the (mirrored) frame, 0..1
      size   wrist-to-knuckle span; it grows as the hand comes closer, which
             gives the depth axis
      angle  roll of the hand in degrees (wrist to middle knuckle), for twisting
      pinch  thumb and index tips together (with hysteresis)
      fist   at least three fingers curled toward the wrist
      open   all four fingers stretched out
      grab   pinch or fist: "I am holding the object"
    """
    if landmarks is None:
        return None
    pts = [_xy(p) for p in landmarks]
    if len(pts) < 21:
        return None

    def dist(a: int, b: int) -> float:
        return math.hypot(pts[a][0] - pts[b][0], pts[a][1] - pts[b][1])

    size = max(1e-4, (dist(0, 9) + dist(5, 17)) / 2.0)
    cx = sum(pts[i][0] for i in _PALM) / len(_PALM)
    cy = sum(pts[i][1] for i in _PALM) / len(_PALM)
    angle = math.degrees(math.atan2(pts[9][0] - pts[0][0], pts[0][1] - pts[9][1]))

    gap = dist(4, 8) / size
    pinch = gap < (PINCH_OFF if was_pinching else PINCH_ON)
    curled = sum(1 for pip, tip in _FINGERS if dist(tip, 0) < dist(pip, 0))
    stretched = sum(1 for pip, tip in _FINGERS if dist(tip, 0) > dist(pip, 0) * 1.12)
    fist = curled >= 3
    is_open = stretched == 4 and not pinch

    return {
        "x": round(cx, 4),
        "y": round(cy, 4),
        "size": round(size, 4),
        "angle": round(angle, 1),
        "pinch": pinch,
        "fist": fist,
        "open": is_open,
        "grab": bool(pinch or fist),
    }


class HandPoseTracker:
    """Keeps per-hand pinch state between frames so hand_pose has hysteresis.

    Hands are matched to the previous frame by nearest palm position, so a
    pinch that is held stays held even when MediaPipe swaps the hand order.
    """

    def __init__(self) -> None:
        self._prev: list[dict] = []

    def update(self, hands: Iterable) -> list[dict]:
        poses: list[dict] = []
        for landmarks in hands or []:
            first = hand_pose(landmarks)
            if first is None:
                continue
            prev = min(self._prev, key=lambda p: math.hypot(p["x"] - first["x"], p["y"] - first["y"]),
                       default=None)
            if prev is not None and math.hypot(prev["x"] - first["x"], prev["y"] - first["y"]) < 0.2 \
                    and prev["pinch"]:
                first = hand_pose(landmarks, was_pinching=True)
            poses.append(first)
        self._prev = poses
        return poses
