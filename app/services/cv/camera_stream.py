from collections.abc import Iterator
import importlib
import threading
import time
from typing import Any


class CameraStream:
    """Non-blocking, decoupled frame grabber that eliminates RTSP/Webcam stream drift."""

    def __init__(self, source: str = "0", max_fps: float = 30.0) -> None:
        self.source = int(source) if str(source).isdigit() else source
        self.max_fps = max_fps
        self._capture: Any = None
        self._running: bool = False
        self._worker_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._latest_frame: Any = None
        self._new_frame_event = threading.Event()

    def start(self) -> "CameraStream":
        try:
            cv2: Any = importlib.import_module("cv2")
            self._capture = cv2.VideoCapture(self.source)
            # Set buffer size to 1 to prevent RTSP stale frame buffering
            try:
                self._capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
        except Exception:
            self._capture = None

        if self._capture is not None and self._capture.isOpened():
            self._running = True
            self._worker_thread = threading.Thread(
                target=self._grab_loop, daemon=True, name="CameraGrabberThread"
            )
            self._worker_thread.start()
        return self

    def _grab_loop(self) -> None:
        """Background thread continuously pulling frames to prevent internal buffer lag."""
        min_interval = 1.0 / self.max_fps if self.max_fps > 0 else 0.0
        while self._running and self._capture is not None and self._capture.isOpened():
            start_time = time.monotonic()
            success, frame = self._capture.read()
            if not success:
                break
            with self._lock:
                self._latest_frame = frame
            self._new_frame_event.set()

            elapsed = time.monotonic() - start_time
            sleep_time = min_interval - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    def read_latest(self) -> Any:
        """Fetch the most recent decoupled frame."""
        with self._lock:
            return self._latest_frame

    def frames(self) -> Iterator[Any]:
        """Yield the newest frames as they arrive without stream lag."""
        while self._running and self._capture is not None and self._capture.isOpened():
            if self._new_frame_event.wait(timeout=0.05):
                self._new_frame_event.clear()
                with self._lock:
                    frame = self._latest_frame
                if frame is not None:
                    yield frame

    def stop(self) -> None:
        self._running = False
        self._new_frame_event.set()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=0.5)
            self._worker_thread = None
        if self._capture is not None:
            self._capture.release()
            self._capture = None
        with self._lock:
            self._latest_frame = None