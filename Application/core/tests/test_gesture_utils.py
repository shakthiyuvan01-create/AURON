from core.gesture_utils import estimate_gesture_state


def test_estimate_gesture_state_reports_no_hand_when_missing_landmarks():
    state = estimate_gesture_state(None)
    assert state["hand_detected"] is False
    assert state["cursor"] is None


def test_estimate_gesture_state_detects_pinch_trigger():
    landmarks = [(0.2, 0.2, 0.0)] * 21
    landmarks[4] = (0.2, 0.2, 0.0)
    landmarks[8] = (0.2, 0.2, 0.0)
    state = estimate_gesture_state(landmarks)
    assert state["pinch"] is True
    assert state["pinch_triggered"] is True


def test_estimate_gesture_state_no_pinch_trigger_on_repeat():
    landmarks = [(0.2, 0.2, 0.0)] * 21
    landmarks[4] = (0.2, 0.2, 0.0)
    landmarks[8] = (0.2, 0.2, 0.0)
    state = estimate_gesture_state(landmarks, prev_pinch=True)
    assert state["pinch"] is True
    assert state["pinch_triggered"] is False


# ── 3D Studio hand pose ────────────────────────────────────────────────────
from core.gesture_utils import HandPoseTracker, hand_pose  # noqa: E402


def _hand(curl: bool = False, pinch_gap: float = 0.2, shift: float = 0.0):
    """Synthetic upright right hand: wrist at bottom, fingers pointing up."""
    pts = [(0.5, 0.8, 0.0)] * 21
    pts[0] = (0.5, 0.8, 0.0)
    for i, (mcp, pip, tip) in enumerate(((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))):
        x = 0.44 + i * 0.04
        pts[mcp] = (x, 0.62, 0.0)
        pts[pip] = (x, 0.52, 0.0)
        pts[pip + 1] = (x, 0.47, 0.0)
        pts[tip] = (x, 0.70, 0.0) if curl else (x, 0.42, 0.0)
    pts[3] = (0.40, 0.66, 0.0)
    pts[4] = (pts[8][0] - pinch_gap, pts[8][1], 0.0)
    return [(x + shift, y, z) for x, y, z in pts]


def test_hand_pose_open_hand_is_not_a_grab():
    pose = hand_pose(_hand())
    assert pose["open"] is True
    assert pose["grab"] is False
    assert abs(pose["angle"]) < 10  # upright


def test_hand_pose_fist_and_pinch_grab():
    assert hand_pose(_hand(curl=True))["fist"] is True
    assert hand_pose(_hand(curl=True))["grab"] is True
    pinch = hand_pose(_hand(pinch_gap=0.0))
    assert pinch["pinch"] is True and pinch["grab"] is True and pinch["open"] is False


def test_hand_pose_needs_21_landmarks():
    assert hand_pose(None) is None
    assert hand_pose([(0, 0, 0)] * 5) is None


def test_pinch_hysteresis_holds_a_slightly_opened_pinch():
    tracker = HandPoseTracker()
    size = hand_pose(_hand())["size"]
    assert tracker.update([_hand(pinch_gap=0.0)])[0]["pinch"] is True
    # Between the start (0.32) and release (0.48) thresholds: still held...
    assert tracker.update([_hand(pinch_gap=0.4 * size)])[0]["pinch"] is True
    # ...but a fresh hand at the same gap does not start a pinch.
    assert HandPoseTracker().update([_hand(pinch_gap=0.4 * size)])[0]["pinch"] is False
    assert tracker.update([_hand(pinch_gap=0.6 * size)])[0]["pinch"] is False


def test_grab_needs_two_frames_then_holds():
    tracker = HandPoseTracker()
    assert tracker.update([_hand(curl=True)])[0]["grab"] is False   # one frame: maybe a blip
    assert tracker.update([_hand(curl=True)])[0]["grab"] is True    # confirmed
    assert tracker.update([_hand(curl=True)])[0]["grab"] is True
    assert tracker.update([_hand()])[0]["grab"] is False            # open hand lets go at once


def test_one_frame_blip_never_grabs():
    tracker = HandPoseTracker()
    tracker.update([_hand()])
    assert tracker.update([_hand(pinch_gap=0.0)])[0]["grab"] is False
    assert tracker.update([_hand()])[0]["grab"] is False


def test_gesture_labels():
    assert hand_pose(_hand())["gesture"] == "open"
    assert hand_pose(_hand(curl=True))["gesture"] == "fist"
    assert hand_pose(_hand(pinch_gap=0.0))["gesture"] == "pinch"


def test_aspect_makes_sideways_gaps_count_fully():
    # The same thumb-index gap: on a 4:3 frame it is wider than it looks in
    # per-axis normalised coordinates, so it must not read as a pinch.
    size = hand_pose(_hand())["size"]
    hand = _hand(pinch_gap=0.29 * size)
    assert hand_pose(hand)["pinch"] is True
    assert hand_pose(hand, aspect=4 / 3)["pinch"] is False
