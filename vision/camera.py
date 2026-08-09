"""Grabbing a frame from a camera.

Small, but two details matter enough to isolate them here.

**The first frames are discarded.** A webcam's auto-exposure and
white-balance take a moment to settle, and the first frame off the
device is usually dark or blurred — which a detector reads as "nothing
there". Counting stock from that frame reports an empty shelf and raises
a discrepancy alert about a shelf that is perfectly full.

**The camera is always released.** A device left open stays locked
against every other program on the machine until the process exits, so
the context manager closes it even when detection raises.
"""

import contextlib
from dataclasses import dataclass

# Frames read and thrown away before the one that counts. Six is about a
# fifth of a second on a 30fps camera — long enough for exposure to
# settle, short enough not to be a wait.
WARMUP_FRAMES = 6


class CameraError(RuntimeError):
    """The camera could not be opened or did not produce a frame."""


@dataclass
class Frame:
    """A captured image plus where it came from."""

    image: object  # numpy array; typed loosely to keep cv2 out of imports
    width: int
    height: int
    camera_index: int


@contextlib.contextmanager
def open_camera(index: int = 0, warmup: int = WARMUP_FRAMES):
    """Yield an opened camera, releasing it whatever happens."""
    import cv2

    # CAP_DSHOW on Windows: the default backend can take several seconds
    # to open a device and sometimes fails outright on built-in cameras.
    capture = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    if not capture.isOpened():
        capture.release()
        raise CameraError(
            f"could not open camera {index}. Another program may be using it, "
            "or the index may be wrong — try --list-cameras."
        )
    try:
        for _ in range(warmup):
            capture.read()
        yield capture
    finally:
        capture.release()


def capture_frame(index: int = 0, warmup: int = WARMUP_FRAMES) -> Frame:
    """Take one settled frame from the camera."""
    with open_camera(index, warmup) as capture:
        ok, image = capture.read()
        if not ok or image is None:
            raise CameraError(f"camera {index} opened but returned no frame")
        height, width = image.shape[:2]
        return Frame(image=image, width=width, height=height, camera_index=index)


def available_cameras(limit: int = 4) -> list[int]:
    """Indices that open and produce a frame.

    Probing is the only reliable way — most machines report devices that
    cannot actually be opened, and a laptop's infra-red sensor usually
    enumerates alongside the real camera.
    """
    import cv2

    found = []
    for index in range(limit):
        capture = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        try:
            if capture.isOpened():
                ok, frame = capture.read()
                if ok and frame is not None:
                    found.append(index)
        finally:
            capture.release()
    return found
