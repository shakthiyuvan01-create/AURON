"""
actions/screen_processor.py: grab the screen or a webcam frame for AURON's vision.

    _capture_screen()  -> (jpeg bytes, "image/jpeg")   primary monitor
    _capture_camera()  -> (jpeg bytes, "image/jpeg")   one webcam frame
    vision_text(angle, question, speak)                capture, describe, speak

Images are scaled to fit 1280x720 and sent as JPEG: big enough to read text,
small enough to upload quickly. The webcam index can be pinned with
"camera_index" in api_keys.json; otherwise the first camera that returns a
non-black frame is used and remembered for this run.
"""
from __future__ import annotations

import base64
import io
import json
import sys

try:
    import cv2
    _CV2 = True
except Exception:                     # vision still works for the screen without OpenCV
    cv2 = None
    _CV2 = False

MAX_SIZE = (1280, 720)
QUALITY = 82
_camera_index: int | None = None


def _settings() -> dict:
    try:
        from core.app_paths import api_keys_file
        return json.loads(api_keys_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _to_jpeg(image) -> tuple[bytes, str]:
    """PIL image -> JPEG bytes no larger than MAX_SIZE."""
    image = image.convert("RGB")
    image.thumbnail(MAX_SIZE)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=QUALITY)
    return out.getvalue(), "image/jpeg"


def _capture_screen() -> tuple[bytes, str]:
    import mss
    from PIL import Image
    with mss.mss() as grabber:
        shot = grabber.grab(grabber.monitors[1])
        return _to_jpeg(Image.frombytes("RGB", shot.size, shot.rgb))


def _cv2_backend() -> int:
    """DirectShow on Windows opens webcams fast; AVFoundation on macOS."""
    if not _CV2:
        return 0
    if sys.platform == "win32":
        return cv2.CAP_DSHOW
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_ANY


def _frame_from(index: int, warmup: int = 5):
    """A frame from camera `index`, or None. The first frames are often black."""
    cap = cv2.VideoCapture(index, _cv2_backend())
    try:
        if not cap.isOpened():
            return None
        frame = None
        for _ in range(max(1, warmup)):
            ok, grabbed = cap.read()
            if ok:
                frame = grabbed
        return frame
    finally:
        cap.release()


def _detect_camera_index() -> int:
    """First camera (0-4) that shows something other than black."""
    global _camera_index
    if _CV2:
        for index in range(5):
            frame = _frame_from(index)
            if frame is not None and float(frame.mean()) > 8:
                _camera_index = index
                return index
    _camera_index = 0
    return 0


def _get_camera_index() -> int:
    pinned = _settings().get("camera_index")
    if isinstance(pinned, int) or (isinstance(pinned, str) and pinned.isdigit()):
        return int(pinned)
    return _camera_index if _camera_index is not None else _detect_camera_index()


def _capture_camera() -> tuple[bytes, str]:
    if not _CV2:
        raise RuntimeError("Webcam vision needs OpenCV (opencv-python).")
    frame = _frame_from(_get_camera_index(), warmup=8)
    if frame is None:
        raise RuntimeError("Camera returned no frame.")
    from PIL import Image
    return _to_jpeg(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))


def vision_text(angle: str = "screen", question: str = "", speak=None) -> str:
    """Look at the screen (or webcam), describe it with the vision model, and speak it."""
    angle = (angle or "screen").strip().lower()
    question = question or "Describe what you see in this image briefly."
    if angle == "camera":
        from actions.camera_vision import look
        answer = look(question)
    elif angle == "screen":
        data, mime = _capture_screen()
        from core import vision
        answer = vision.describe(question, base64.b64encode(data).decode("ascii"), mime)
    else:
        raise ValueError("Vision angle must be 'screen' or 'camera'.")
    if speak:
        speak(answer)
    return answer
