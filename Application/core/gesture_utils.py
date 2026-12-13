import math
from typing import Iterable, Optional


def estimate_gesture_state(
    landmarks: Optional[Iterable[tuple[float, float, float]]],
    prev_pinch: bool = False,
) -> dict:
    """Translate hand landmarks into a simplified gesture state.

    The implementation intentionally keeps the logic lightweight so it can be
    reused in tests and in the UI without depending on Qt.
    """
    if not landmarks or len(landmarks) < 21:
        return {
            "hand_detected": False,
            "cursor": None,
            "pinch": False,
            "pinch_triggered": False,
        }

    # landmarks are expected as normalized coordinates (x,y,z) in range [0..1]
    index_tip = landmarks[8]
    thumb_tip = landmarks[4]
    dx = thumb_tip[0] - index_tip[0]
    dy = thumb_tip[1] - index_tip[1]
    distance = math.hypot(dx, dy)
    pinch = distance < 0.06

    # Return normalized cursor (0..1) for easier mapping to any screen
    cursor = (float(index_tip[0]), float(index_tip[1]))

    return {
        "hand_detected": True,
        "cursor": cursor,
        "pinch": pinch,
        "pinch_triggered": bool(pinch and not prev_pinch),
    }


# ── 3D Studio hand pose ────────────────────────────────────────────────────
# Landmark ids (MediaPipe Hands): 0 wrist, 4 thumb tip, 8 index tip,
# finger (pip, tip) pairs below, 5/9/13/17 the knuckles across the palm.
_FINGERS = ((6, 8), (10, 12), (14, 16), (18, 20))
_PALM = (0, 5, 9, 13, 17)
PINCH_ON = 0.32    # thumb-index gap / hand size that starts a pinch
PINCH_OFF = 0.48   # ...and the larger gap that ends it (hysteresis, no flicker)
FIST_ON = 3        # curled fingers that make a fist
FIST_OFF = 1       # a held fist ends only when no more than this many stay curled
GRAB_CONFIRM_FRAMES = 2   # a grab must be seen this many frames in a row to count
Z_WEIGHT = 0.5     # MediaPipe depth is noisier than x/y: count it at half weight


def _xyz(p) -> tuple[float, float, float]:
    if hasattr(p, "x"):
        return float(p.x), float(p.y), float(getattr(p, "z", 0.0) or 0.0)
    return float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0


def hand_pose(landmarks, was_pinching: bool = False, aspect: float = 1.0,
              was_fist: bool = False) -> Optional[dict]:
    """One hand's pose for driving 3D objects, or None without 21 landmarks.

    Everything is measured relative to the hand's own size, so it works the
    same near and far from the camera and at any wrist angle. `aspect` is the
    camera frame's width / height: landmarks are normalised per axis, so
    without it a sideways gap looks smaller than the same gap upright.
      x, y   palm centre in the (mirrored) frame, 0..1
      size   wrist-to-knuckle span; it grows as the hand comes closer, which
             gives the depth axis
      angle  roll of the hand in degrees (wrist to middle knuckle), for twisting
      pinch  thumb and index tips together (with hysteresis)
      fist   fingers curled toward the wrist (with hysteresis)
      open   all four fingers stretched out
      grab   pinch or fist: "I am holding the object"
      gesture  what was recognised, for the on-screen hint:
             pinch | fist | open | point | hand
    """
    if landmarks is None:
        return None
    raw = [_xyz(p) for p in landmarks]
    if len(raw) < 21:
        return None
    pts = [(x * aspect, y, z * aspect * Z_WEIGHT) for x, y, z in raw]

    def dist(a: int, b: int) -> float:
        (ax, ay, az), (bx, by, bz) = pts[a], pts[b]
        return math.sqrt((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2)

    size = max(1e-4, (dist(0, 9) + dist(5, 17)) / 2.0)
    cx = sum(raw[i][0] for i in _PALM) / len(_PALM)
    cy = sum(raw[i][1] for i in _PALM) / len(_PALM)
    angle = math.degrees(math.atan2(pts[9][0] - pts[0][0], pts[0][1] - pts[9][1]))

    # The thumb tip may meet the index tip or the side of the index finger.
    gap = min(dist(4, 8), dist(4, 7) * 1.15) / size
    pinch = gap < (PINCH_OFF if was_pinching else PINCH_ON)
    curled = sum(1 for pip, tip in _FINGERS if dist(tip, 0) < dist(pip, 0))
    stretched = sum(1 for pip, tip in _FINGERS if dist(tip, 0) > dist(pip, 0) * 1.12)
    fist = curled > FIST_OFF if was_fist else curled >= FIST_ON
    is_open = stretched == 4 and not pinch and not fist
    index_up = dist(8, 0) > dist(6, 0) * 1.12
    point = index_up and curled >= 2 and not pinch and not fist   # index out, the rest folded

    gesture = "pinch" if pinch else "fist" if fist else "open" if is_open else "point" if point else "hand"
    return {
        "x": round(cx, 4),
        "y": round(cy, 4),
        "size": round(size, 4),
        "angle": round(angle, 1),
        "pinch": pinch,
        "fist": fist,
        "open": is_open,
        "grab": bool(pinch or fist),
        "gesture": gesture,
    }


class HandPoseTracker:
    """Keeps per-hand state between frames: hysteresis and grab confirmation.

    Hands are matched to the previous frame by nearest palm position, so a
    pinch that is held stays held even when MediaPipe swaps the hand order.
    A new grab only counts once it has been seen for GRAB_CONFIRM_FRAMES
    frames in a row, so a finger passing the thumb doesn't snatch an object.
    """

    def __init__(self, aspect: float = 1.0) -> None:
        self.aspect = aspect
        self._prev: list[dict] = []

    def update(self, hands: Iterable) -> list[dict]:
        poses: list[dict] = []
        for landmarks in hands or []:
            first = hand_pose(landmarks, aspect=self.aspect)
            if first is None:
                continue
            prev = min(self._prev, key=lambda p: math.hypot(p["x"] - first["x"], p["y"] - first["y"]),
                       default=None)
            if prev is not None and math.hypot(prev["x"] - first["x"], prev["y"] - first["y"]) >= 0.2:
                prev = None
            pose = first
            if prev is not None and (prev["pinch"] or prev["fist"]):
                pose = hand_pose(landmarks, was_pinching=prev["pinch"], aspect=self.aspect,
                                 was_fist=prev["fist"])
            raw_grab = pose["grab"]
            streak = (prev["_streak"] + 1 if prev is not None and prev["_raw_grab"] else 1) if raw_grab else 0
            held = prev is not None and prev["grab"]
            pose["_raw_grab"] = raw_grab
            pose["_streak"] = streak
            pose["grab"] = raw_grab and (held or streak >= GRAB_CONFIRM_FRAMES)
            poses.append(pose)
        self._prev = poses
        return [{k: v for k, v in p.items() if not k.startswith("_")} for p in poses]
