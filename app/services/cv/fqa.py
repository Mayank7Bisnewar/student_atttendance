from dataclasses import dataclass, field
import importlib
from math import degrees
from typing import Any
import numpy as np


@dataclass(frozen=True)
class FQAResult:
    is_valid: bool
    quality_score: float
    sharpness: float
    exposure: float
    yaw: float
    pitch: float
    slot: str  # "live_frontal", "live_left", "live_right", "other"
    reasons: list[str] = field(default_factory=list)


class FaceQualityAssessor:
    """Evaluates face image quality, exposure, sharpness, and estimated pose."""

    def __init__(
        self,
        min_sharpness: float = 120.0,
        min_width: int = 112,
        min_height: int = 112,
        min_exposure: float = 80.0,
        max_exposure: float = 200.0,
    ) -> None:
        self.min_sharpness = min_sharpness
        self.min_width = min_width
        self.min_height = min_height
        self.min_exposure = min_exposure
        self.max_exposure = max_exposure

    def _to_gray(self, image: Any) -> np.ndarray:
        if not isinstance(image, np.ndarray):
            return np.array(image, dtype=np.uint8)
        if len(image.shape) == 2:
            return image
        if len(image.shape) == 3:
            if image.shape[2] == 1:
                return image[:, :, 0]
            try:
                cv2: Any = importlib.import_module("cv2")
                return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            except Exception:
                # Fallback to standard luminance formula
                return np.dot(image[..., :3], [0.114, 0.587, 0.299]).astype(np.uint8)
        return image

    def compute_sharpness(self, gray: np.ndarray) -> float:
        """Calculate image sharpness using Laplacian variance."""
        try:
            cv2: Any = importlib.import_module("cv2")
            laplacian = cv2.Laplacian(gray, cv2.CV_64F)
            return float(laplacian.var())
        except Exception:
            # Fallback second-derivative filter
            if gray.shape[0] < 3 or gray.shape[1] < 3:
                return 0.0
            kernel = np.array([[0, 1, 0], [1, -4, 1], [0, 1, 0]], dtype=np.float64)
            # Center slice approximation
            sub = gray[1:-1, 1:-1].astype(np.float64)
            lap = (
                gray[:-2, 1:-1]
                + gray[2:, 1:-1]
                + gray[1:-1, :-2]
                + gray[1:-1, 2:]
                - 4.0 * sub
            )
            return float(np.var(lap))

    def estimate_pose(
        self, landmarks: list[tuple[float, float]] | None
    ) -> tuple[float, float, str]:
        """Estimate yaw and pitch angles in degrees from 5-point facial landmarks.

        Expected order: [left_eye, right_eye, nose, left_mouth, right_mouth].
        Returns (yaw, pitch, slot).
        """
        if not landmarks or len(landmarks) < 5:
            return 0.0, 0.0, "live_frontal"

        left_eye, right_eye, nose, left_mouth, right_mouth = landmarks[:5]
        eye_dist = right_eye[0] - left_eye[0]
        if eye_dist <= 0:
            return 0.0, 0.0, "other"

        # Yaw estimation from eye-nose horizontal ratios
        d_left = nose[0] - left_eye[0]
        d_right = right_eye[0] - nose[0]
        ratio = (d_left - d_right) / eye_dist
        yaw = float(ratio * 45.0)

        # Pitch estimation from eye-nose-mouth vertical ratio
        eye_y_avg = (left_eye[1] + right_eye[1]) / 2.0
        mouth_y_avg = (left_mouth[1] + right_mouth[1]) / 2.0
        face_h = mouth_y_avg - eye_y_avg
        if face_h > 0:
            nose_vertical_pos = (nose[1] - eye_y_avg) / face_h
            pitch = float((nose_vertical_pos - 0.5) * 40.0)
        else:
            pitch = 0.0

        # Classify slot based on yaw angle
        if abs(yaw) <= 10.0:
            slot = "live_frontal"
        elif 12.0 <= yaw <= 30.0:
            slot = "live_left"
        elif -30.0 <= yaw <= -12.0:
            slot = "live_right"
        else:
            slot = "other"

        return yaw, pitch, slot

    def evaluate(
        self,
        image_crop: Any,
        landmarks: list[tuple[float, float]] | None = None,
    ) -> FQAResult:
        """Run complete Face Quality Assessment on a detected face crop."""
        reasons: list[str] = []
        if image_crop is None:
            return FQAResult(
                is_valid=False,
                quality_score=0.0,
                sharpness=0.0,
                exposure=0.0,
                yaw=0.0,
                pitch=0.0,
                slot="other",
                reasons=["No image crop provided"],
            )

        gray = self._to_gray(image_crop)
        height, width = gray.shape[:2]

        if width < self.min_width or height < self.min_height:
            reasons.append(
                f"Face resolution too small ({width}x{height} < {self.min_width}x{self.min_height})"
            )

        sharpness = self.compute_sharpness(gray)
        if sharpness < self.min_sharpness:
            reasons.append(
                f"Face too blurry (sharpness {sharpness:.1f} < {self.min_sharpness})"
            )

        exposure = float(np.mean(gray)) if gray.size > 0 else 0.0
        if exposure < self.min_exposure or exposure > self.max_exposure:
            reasons.append(
                f"Improper exposure ({exposure:.1f} not in [{self.min_exposure}, {self.max_exposure}])"
            )

        yaw, pitch, slot = self.estimate_pose(landmarks)
        if slot == "other":
            reasons.append(f"Extreme head angle (|yaw|={abs(yaw):.1f}° exceeds threshold)")

        # Calculate a normalized quality score (0.0 to 1.0)
        sharpness_factor = min(sharpness / 300.0, 1.0)
        exposure_penalty = abs(exposure - 140.0) / 140.0
        exposure_factor = max(0.0, 1.0 - exposure_penalty)
        resolution_factor = min((width * height) / (224.0 * 224.0), 1.0)

        quality_score = float(
            round(
                0.5 * sharpness_factor + 0.3 * exposure_factor + 0.2 * resolution_factor,
                4,
            )
        )

        is_valid = len(reasons) == 0
        return FQAResult(
            is_valid=is_valid,
            quality_score=quality_score,
            sharpness=round(sharpness, 2),
            exposure=round(exposure, 2),
            yaw=round(yaw, 2),
            pitch=round(pitch, 2),
            slot=slot,
            reasons=reasons,
        )
