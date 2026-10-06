"""Face Detection Module.

Supports:
1. Deep Learning Engine (InsightFace / YOLO / ONNX):
   High accuracy for multi-scale, 10-meter classroom environments.
2. Lightweight OpenCV Haar Cascade Fallback:
   Guarantees fast, dependency-free execution for local development and unit tests.
"""

from dataclasses import dataclass, field
import importlib
import logging
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FaceBox:
    """Represents a detected face with coordinates, landmarks, and optional embedding."""
    x: int
    y: int
    width: int
    height: int
    confidence: float = 1.0
    landmarks: list[tuple[float, float]] = field(default_factory=list)
    embedding: list[float] | None = None

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.width, self.height)


# Type alias for external agent consistency
FaceDetection = FaceBox


class FaceDetector:
    """Detects face bounding boxes and facial landmarks."""

    def __init__(self, mode: str | None = None, onnx_model_path: str | None = None) -> None:
        self.mode = mode or get_settings().cv_mode
        self.onnx_model_path = onnx_model_path
        self._insightface_app: Any = None
        self._yolo_model: Any = None
        self._init_engine()

    def _init_engine(self) -> None:
        """Initializes the selected face detection engine with safe fallbacks."""
        if self.mode in ("insightface", "deep_learning"):
            try:
                from insightface.app import FaceAnalysis

                app = FaceAnalysis(name="buffalo_sc", providers=["CPUExecutionProvider"])
                app.prepare(ctx_id=0, det_size=(640, 640))
                self._insightface_app = app
                logger.info("InsightFace deep-learning detector successfully loaded.")
                return
            except Exception as e:
                logger.warning("Could not load InsightFace (%s). Falling back to Haar.", e)

        if self.mode == "yolo":
            try:
                from ultralytics import YOLO

                self._yolo_model = YOLO("yolov8n.pt")
                logger.info("YOLO detector successfully loaded.")
                return
            except Exception as e:
                logger.warning("Could not load YOLO (%s). Falling back to Haar.", e)

        # Default fallback
        self.mode = "haar"

    def detect(self, frame: Any) -> list[FaceBox]:
        """Detects faces in a frame and returns bounding boxes with landmarks."""
        if frame is None:
            return []

        # 1. Try InsightFace deep-learning detection (RetinaFace / SCRFD)
        if self._insightface_app is not None:
            try:
                return self._detect_insightface(frame)
            except Exception as e:
                logger.warning("InsightFace detection failed: %s. Using Haar fallback.", e)

        # 2. Try YOLO detection
        if self._yolo_model is not None:
            try:
                return self._detect_yolo(frame)
            except Exception as e:
                logger.warning("YOLO detection failed: %s. Using Haar fallback.", e)

        # 3. Fallback to OpenCV Haar Cascade
        return self._detect_haar(frame)

    def _detect_insightface(self, frame: Any) -> list[FaceBox]:
        """Deep learning detector: captures distant 10-meter faces and low-light angles."""
        faces = self._insightface_app.get(frame)
        results: list[FaceBox] = []
        for face in faces:
            x1, y1, x2, y2 = face.bbox
            width = max(1, int(x2 - x1))
            height = max(1, int(y2 - y1))
            conf = float(face.det_score) if hasattr(face, "det_score") else 1.0

            # Real 5-point facial landmarks predicted by deep network
            landmarks: list[tuple[float, float]] = []
            if getattr(face, "kps", None) is not None:
                landmarks = [(float(pt[0]), float(pt[1])) for pt in face.kps]

            embedding = (
                face.embedding.tolist()
                if getattr(face, "embedding", None) is not None
                else None
            )

            results.append(
                FaceBox(
                    x=int(x1),
                    y=int(y1),
                    width=width,
                    height=height,
                    confidence=round(conf, 3),
                    landmarks=landmarks,
                    embedding=embedding,
                )
            )
        return results

    def _detect_yolo(self, frame: Any) -> list[FaceBox]:
        """YOLOv8 bounding box detection."""
        results_yolo = self._yolo_model(frame, verbose=False)
        results: list[FaceBox] = []
        for r in results_yolo:
            for box in r.boxes:
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                conf = float(box.conf[0].item())
                width = int(x2 - x1)
                height = int(y2 - y1)
                landmarks = self._estimate_landmarks_from_box(int(x1), int(y1), width, height)
                results.append(
                    FaceBox(
                        x=int(x1),
                        y=int(y1),
                        width=width,
                        height=height,
                        confidence=round(conf, 3),
                        landmarks=landmarks,
                    )
                )
        return results

    def _estimate_landmarks_from_box(
        self, x: int, y: int, width: int, height: int
    ) -> list[tuple[float, float]]:
        """Synthesizes standard 5-point facial landmarks based on face anthropometry."""
        left_eye = (float(x + 0.32 * width), float(y + 0.38 * height))
        right_eye = (float(x + 0.68 * width), float(y + 0.38 * height))
        nose = (float(x + 0.50 * width), float(y + 0.58 * height))
        left_mouth = (float(x + 0.36 * width), float(y + 0.78 * height))
        right_mouth = (float(x + 0.64 * width), float(y + 0.78 * height))
        return [left_eye, right_eye, nose, left_mouth, right_mouth]

    def _detect_haar(self, frame: Any) -> list[FaceBox]:
        """OpenCV Haar Cascade detection (lightweight fallback)."""
        try:
            cv2: Any = importlib.import_module("cv2")
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            classifier = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            )
            raw_boxes = classifier.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=4, minSize=(30, 30)
            )
            results: list[FaceBox] = []
            for x, y, width, height in raw_boxes:
                landmarks = self._estimate_landmarks_from_box(
                    int(x), int(y), int(width), int(height)
                )
                results.append(
                    FaceBox(
                        x=int(x),
                        y=int(y),
                        width=int(width),
                        height=int(height),
                        confidence=1.0,
                        landmarks=landmarks,
                    )
                )
            return results
        except Exception:
            return []