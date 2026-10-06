"""Computer vision pipeline and biometric harvesting services."""

from app.services.cv.attendance_engine import (
    AttendanceDebouncer,
    AttendanceEngine,
    RecognitionEvent,
)
from app.services.cv.camera_stream import CameraStream
from app.services.cv.detector import FaceBox, FaceDetector
from app.services.cv.fqa import FaceQualityAssessor, FQAResult
from app.services.cv.gallery_manager import GalleryManager
from app.services.cv.recognizer import FaceRecognizer, cosine_similarity

__all__ = [
    "AttendanceDebouncer",
    "AttendanceEngine",
    "RecognitionEvent",
    "CameraStream",
    "FaceBox",
    "FaceDetector",
    "FaceQualityAssessor",
    "FQAResult",
    "GalleryManager",
    "FaceRecognizer",
    "cosine_similarity",
]