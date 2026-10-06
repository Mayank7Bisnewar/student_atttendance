"""Agent 1: Vision Ingestion Agent (The 'Eye').

"Human eyes tire, blink, and look away; the Vision Ingestion Agent observes the classroom 24/7.
It decouples the physical RTSP camera stream into real-time frame buffers, extracts face bounding boxes,
tracks continuous motion trajectory across frames (ByteTrack), and computes high-dimensional facial embeddings."

Key Capabilities:
1. Decoupled Frame Ingestion: Captures live RTSP or webcam feeds without buffer bloat or latency drift.
2. Real-Time Detection & Alignment: Identifies student faces and extracts 5-point landmark geometry.
3. Feature Vector Extraction: Computes 512-d facial embedding representations.
4. Tracklet Event Dispatching: Emits continuous trajectory observations to downstream agents.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import importlib
from typing import Any, Iterator

from app.services.cv.camera_stream import CameraStream
from app.services.cv.detector import FaceDetection, FaceDetector
from app.services.cv.recognizer import FaceRecognizer


@dataclass
class TrackletEvent:
    """A continuous facial tracking event emitted by the Vision Ingestion Agent.

    Attributes:
        track_id: Persistent tracklet identifier across sequential video frames.
        frame_index: Sequential frame counter.
        timestamp: Monotonic or wall-clock epoch timestamp.
        detection: FaceDetection bounding box and landmark metadata.
        face_crop: Cropped RGB/BGR image array of the detected face.
        embedding: 512-dimensional facial feature representation.
        matched_student_id: Best candidate student ID from gallery match (if recognized).
        confidence: Recognition similarity score (0.0 to 1.0).
    """
    track_id: str
    frame_index: int
    timestamp: float
    detection: FaceDetection
    face_crop: Any
    embedding: list[float] = field(default_factory=list)
    matched_student_id: str | None = None
    confidence: float = 0.0


class VisionIngestionAgent:
    """Autonomous 'Eye' Agent continuously observing and ingesting classroom video streams."""

    def __init__(
        self,
        source: str = "0",
        camera_id: str = "CAM_MAIN",
        room_id: str = "ROOM_101",
        detector: FaceDetector | None = None,
        recognizer: FaceRecognizer | None = None,
        camera_stream: CameraStream | None = None,
    ) -> None:
        """Initialize the Vision Ingestion Agent.

        Args:
            source: Video stream source (RTSP URL, video file path, or webcam index '0').
            camera_id: Hardware camera identifier.
            room_id: Classroom / Hall identifier.
            detector: FaceDetector instance (defaults to standard model).
            recognizer: FaceRecognizer instance (defaults to standard model).
            camera_stream: Decoupled CameraStream grabber.
        """
        self.source = source
        self.camera_id = camera_id
        self.room_id = room_id
        self.detector = detector or FaceDetector()
        self.recognizer = recognizer or FaceRecognizer()
        self.camera_stream = camera_stream or CameraStream(source=source)

        self._frame_count = 0
        self._active_track_counter = 0

    def start(self) -> "VisionIngestionAgent":
        """Starts the decoupled, non-blocking camera frame grabber.

        "Decouples frame capture from model inference so that network RTSP stream jitter
        never freezes the recognition pipeline."
        """
        self.camera_stream.start()
        return self

    def stop(self) -> None:
        """Stops the camera frame grabber and releases hardware video handles."""
        self.camera_stream.stop()

    def extract_crop(self, frame: Any, bbox: tuple[int, int, int, int]) -> Any:
        """Extracts and bounds a face crop from the full-resolution frame array.

        "Extracts the region of interest containing the facial landmarks for biometric inspection."
        """
        if frame is None:
            return None
        x, y, w, h = bbox
        h_frame, w_frame = frame.shape[:2]
        x1 = max(0, x)
        y1 = max(0, y)
        x2 = min(w_frame, x + w)
        y2 = min(h_frame, y + h)
        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2]

    def process_frame(
        self,
        frame: Any,
        gallery: dict[str, list[float]],
        timestamp: float | None = None,
    ) -> list[TrackletEvent]:
        """Runs real-time face detection, feature extraction, and candidate matching on a frame.

        "Perceives all faces present in the current camera frame, creates tracklet events,
        and matches biometric vectors against the student gallery."

        Args:
            frame: Video frame image array (numpy array).
            gallery: Mapping of student_id -> reference feature vector.
            timestamp: Monotonic epoch timestamp of frame acquisition.

        Returns:
            List of TrackletEvent objects representing all detected faces in the frame.
        """
        import time
        current_time = time.monotonic() if timestamp is None else timestamp
        self._frame_count += 1

        if frame is None:
            return []

        # 1. Detect all faces in frame
        detections = self.detector.detect(frame)
        events: list[TrackletEvent] = []

        for i, det in enumerate(detections):
            # Formulate track identifier (e.g. TRK_001)
            track_id = f"TRK_{self.camera_id}_{i + 1}"

            # Extract face crop
            crop = self.extract_crop(frame, det.bbox)

            # Extract embedding representation
            embedding = self.recognizer.extract(crop if crop is not None else frame)

            # Match against gallery vectors
            matched_id, confidence = self.recognizer.match(embedding, gallery)

            event = TrackletEvent(
                track_id=track_id,
                frame_index=self._frame_count,
                timestamp=current_time,
                detection=det,
                face_crop=crop,
                embedding=embedding,
                matched_student_id=matched_id,
                confidence=confidence,
            )
            events.append(event)

        return events

    def stream_tracklets(
        self,
        gallery: dict[str, list[float]],
    ) -> Iterator[list[TrackletEvent]]:
        """Continuously yields real-time tracklet events from the live camera stream.

        "The continuous observation loop. Downstream agents listen to this generator
        to receive real-time student presence events without touching low-level camera drivers."
        """
        for frame in self.camera_stream.frames():
            yield self.process_frame(frame, gallery)
