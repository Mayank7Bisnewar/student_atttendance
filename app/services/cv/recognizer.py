from dataclasses import dataclass
from math import sqrt
from pathlib import Path
import struct
from threading import RLock
from typing import Any

import cv2
import numpy as np


@dataclass(frozen=True)
class EnrollmentImageAnalysis:
    embedding: list[float]
    confidence: float
    normalized_image: bytes


ENROLLMENT_POSES = ("left", "right", "center", "down", "up")
MAX_ENROLLMENT_IMAGE_DIMENSION = 4096
MAX_ENROLLMENT_IMAGE_PIXELS = 16_000_000


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sqrt(sum(value * value for value in left))
    right_norm = sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def _enrollment_image_dimensions(image_bytes: bytes) -> tuple[int, int]:
    if (
        image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        and len(image_bytes) >= 24
        and image_bytes[12:16] == b"IHDR"
    ):
        return struct.unpack(">II", image_bytes[16:24])

    if not image_bytes.startswith(b"\xff\xd8"):
        raise ValueError("Enrollment photos must be JPEG or PNG images")

    start_of_frame_markers = {
        0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
    }
    offset = 2
    while offset < len(image_bytes):
        if image_bytes[offset] != 0xFF:
            raise ValueError("The uploaded file is not a supported image")
        while offset < len(image_bytes) and image_bytes[offset] == 0xFF:
            offset += 1
        if offset >= len(image_bytes):
            break
        marker = image_bytes[offset]
        offset += 1
        if marker in {0xDA, 0xD9}:
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if offset + 2 > len(image_bytes):
            break
        segment_length = int.from_bytes(image_bytes[offset : offset + 2], "big")
        if segment_length < 2 or offset + segment_length > len(image_bytes):
            break
        if marker in start_of_frame_markers:
            if segment_length < 7:
                break
            height = int.from_bytes(image_bytes[offset + 3 : offset + 5], "big")
            width = int.from_bytes(image_bytes[offset + 5 : offset + 7], "big")
            return width, height
        offset += segment_length
    raise ValueError("The uploaded file is not a supported image")


class FaceRecognizer:
    def __init__(
        self,
        threshold: float = 0.363,
        margin: float = 0.05,
        detector_model_path: str = "",
        recognizer_model_path: str = "",
        detection_threshold: float = 0.85,
        min_face_size: int = 64,
    ) -> None:
        self.threshold = threshold
        self.margin = margin
        self.detector_model_path = Path(detector_model_path)
        self.recognizer_model_path = Path(recognizer_model_path)
        self.detection_threshold = detection_threshold
        self.min_face_size = min_face_size
        self._detector: Any = None
        self._recognizer: Any = None
        self._lock = RLock()

    @property
    def model_version(self) -> str:
        return f"yunet:{self.detector_model_path.name}+sface:{self.recognizer_model_path.name}"

    def _load_models(self) -> None:
        if self._detector is not None and self._recognizer is not None:
            return
        if not self.detector_model_path.is_file() or not self.recognizer_model_path.is_file():
            raise RuntimeError(
                "Face models are missing; configure FACE_DETECTOR_MODEL and "
                "FACE_RECOGNIZER_MODEL with YuNet and SFace ONNX files."
            )
        if not hasattr(cv2, "FaceDetectorYN_create") or not hasattr(
            cv2, "FaceRecognizerSF_create"
        ):
            raise RuntimeError("The installed OpenCV build lacks YuNet/SFace support")

        try:
            self._detector = cv2.FaceDetectorYN_create(
                str(self.detector_model_path),
                "",
                (320, 320),
                self.detection_threshold,
                0.3,
                5000,
            )
        except cv2.error as error:
            raise RuntimeError(
                f"Unable to load YuNet detector model at "
                f"'{self.detector_model_path}': {error}"
            ) from error
        try:
            self._recognizer = cv2.FaceRecognizerSF_create(
                str(self.recognizer_model_path), ""
            )
        except cv2.error as error:
            raise RuntimeError(
                f"Unable to load SFace recognizer model at "
                f"'{self.recognizer_model_path}': {error}"
            ) from error

    def _embed_frame(self, frame: Any, require_single: bool) -> list[tuple[list[float], float]]:
        detected_faces = self._detect_faces(frame)
        if require_single and len(detected_faces) != 1:
            raise ValueError("Each enrollment photo must contain exactly one face")

        embeddings = []
        for face in detected_faces:
            confidence = float(face[-1])
            if confidence < self.detection_threshold or min(
                float(face[2]), float(face[3])
            ) < self.min_face_size:
                if require_single:
                    raise ValueError(
                        "The face is too small or unclear; use a closer, sharper photo"
                    )
                continue
            try:
                embedding = self._embedding(frame, face)
            except ValueError:
                if require_single:
                    raise
                continue
            embeddings.append((embedding, confidence))
        return embeddings

    def _detect_faces(self, frame: Any) -> list[Any]:
        self._load_models()
        height, width = frame.shape[:2]
        self._detector.setInputSize((width, height))
        _, faces = self._detector.detect(frame)
        return [] if faces is None else list(faces)

    def _embedding(self, frame: Any, face: Any) -> list[float]:
        aligned = self._recognizer.alignCrop(frame, face)
        feature = self._recognizer.feature(aligned).reshape(-1).astype(np.float32)
        norm = float(np.linalg.norm(feature))
        if norm == 0:
            raise ValueError("Could not create a face embedding from this photo")
        return (feature / norm).tolist()

    def embed_frame(self, frame: Any) -> list[tuple[list[float], float]]:
        with self._lock:
            return self._embed_frame(frame, require_single=False)

    def embed_image(self, image_bytes: bytes) -> tuple[list[float], float, bytes]:
        analysis = self.analyze_enrollment_image(image_bytes)
        return analysis.embedding, analysis.confidence, analysis.normalized_image

    def analyze_enrollment_image(self, image_bytes: bytes) -> EnrollmentImageAnalysis:
        with self._lock:
            frame, face, confidence = self._single_enrollment_face(image_bytes)
            embedding = self._embedding(frame, face)
            success, normalized_image = cv2.imencode(
                ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90]
            )
            if not success:
                raise ValueError("Could not normalize the uploaded photo")
            return EnrollmentImageAnalysis(
                embedding=embedding,
                confidence=confidence,
                normalized_image=normalized_image.tobytes(),
            )

    def validate_enrollment_photo(self, image_bytes: bytes) -> None:
        with self._lock:
            self._single_enrollment_face(image_bytes)

    def _single_enrollment_face(self, image_bytes: bytes) -> tuple[Any, Any, float]:
        width, height = _enrollment_image_dimensions(image_bytes)
        if (
            width < 1
            or height < 1
            or width > MAX_ENROLLMENT_IMAGE_DIMENSION
            or height > MAX_ENROLLMENT_IMAGE_DIMENSION
            or width * height > MAX_ENROLLMENT_IMAGE_PIXELS
        ):
            raise ValueError("Enrollment photos must not exceed 16 megapixels")
        frame = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("The uploaded file is not a supported image")
        faces = self._detect_faces(frame)
        if len(faces) != 1:
            raise ValueError("Each enrollment photo must contain exactly one face")
        face = faces[0]
        confidence = float(face[-1])
        if confidence < self.detection_threshold or min(
            float(face[2]), float(face[3])
        ) < self.min_face_size:
            raise ValueError(
                "The face is too small or unclear; use a closer, sharper photo"
            )
        return frame, face, confidence

    def match(
        self,
        embedding: list[float],
        candidates: dict[str, list[float] | list[list[float]]],
    ) -> tuple[str | None, float]:
        return self.match_prepared(embedding, self.prepare_gallery(candidates))

    @staticmethod
    def prepare_gallery(
        candidates: dict[str, list[float] | list[list[float]]],
    ) -> tuple[np.ndarray, np.ndarray, list[str]]:
        vectors: list[np.ndarray] = []
        owners: list[int] = []
        student_ids: list[str] = []
        student_indexes: dict[str, int] = {}
        for student_id, known in candidates.items():
            if not known:
                continue
            known_vectors = [known] if np.isscalar(known[0]) else known
            for vector in known_vectors:
                normalized = np.asarray(vector, dtype=np.float32).reshape(-1)
                norm = float(np.linalg.norm(normalized))
                if not norm or not np.isfinite(norm):
                    continue
                if vectors and normalized.size != vectors[0].size:
                    continue
                normalized /= norm
                vectors.append(normalized)
                if student_id not in student_indexes:
                    student_indexes[student_id] = len(student_ids)
                    student_ids.append(student_id)
                owners.append(student_indexes[student_id])
        if not vectors:
            return np.empty((0, 0), dtype=np.float32), np.array([], dtype=np.int32), []
        return np.vstack(vectors), np.asarray(owners, dtype=np.int32), student_ids

    def match_prepared(
        self,
        embedding: list[float],
        gallery: tuple[np.ndarray, np.ndarray, list[str]],
    ) -> tuple[str | None, float]:
        matrix, owners, student_ids = gallery
        if not len(matrix):
            return None, 0.0
        query = np.asarray(embedding, dtype=np.float32).reshape(-1)
        if query.size != matrix.shape[1]:
            return None, 0.0
        norm = float(np.linalg.norm(query))
        if not norm or not np.isfinite(norm):
            return None, 0.0
        scores = matrix @ (query / norm)
        student_scores = np.full(len(student_ids), -1.0, dtype=np.float32)
        np.maximum.at(student_scores, owners, scores)
        best_index = int(np.argmax(student_scores))
        score = float(np.clip(student_scores[best_index], -1.0, 1.0))
        runner_up = np.partition(student_scores, -2)[-2] if len(student_ids) > 1 else -1.0
        has_margin = len(student_ids) == 1 or score - float(runner_up) >= self.margin
        student_id = student_ids[best_index]
        return (student_id, score) if score >= self.threshold and has_margin else (None, score)
