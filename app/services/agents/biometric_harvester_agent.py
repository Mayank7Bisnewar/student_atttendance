"""Agent 2: Biometric Harvester Agent (The 'Curator').

"Taking manual photos of 5,000 students across 5 different angles would take weeks of administrative agony.
The Biometric Harvester Agent watches live classroom video, evaluates the quality of every face crop
using Laplacian variance and landmark geometry, and automatically harvests pristine frontal and side-angle
biometric assets directly into the student gallery with ZERO human tagging."

Key Capabilities:
1. Face Quality Assessment (FQA): Measures image sharpness, exposure balance, and pose angles (yaw/pitch).
2. Identity Drift Guardrail: Requires >= 0.82 match confidence against ERP ground truth before saving.
3. Multi-Slot Auto-Curation: Categorizes and stores optimal crops into slots:
   - 'live_frontal' (yaw between -15° and +15°)
   - 'live_left' (yaw < -15°)
   - 'live_right' (yaw > +15°)
4. Quality Superseding: Only replaces an existing asset if the new crop is at least 20% sharper/better.
"""

from dataclasses import dataclass
from typing import Any

from app.models.common import FaceAsset, Student
from app.services.cv.fqa import FaceQualityAssessor, FQAResult
from app.services.cv.gallery_manager import GalleryManager


@dataclass
class HarvestDecision:
    """The decision result emitted by the Biometric Harvester Agent.

    Attributes:
        harvested: True if a new facial crop was saved into the gallery.
        slot: Target gallery slot ('live_frontal', 'live_left', 'live_right', or None).
        quality_score: Evaluated composite quality score of the crop.
        fqa_result: Detailed breakdown from the FaceQualityAssessor.
        asset: The newly created FaceAsset entity (if harvested).
        message: Plain-English explanation of why the asset was harvested or skipped.
    """
    harvested: bool
    slot: str | None
    quality_score: float
    fqa_result: FQAResult | None
    asset: FaceAsset | None = None
    message: str = ""


class BiometricHarvesterAgent:
    """Autonomous 'Curator' Agent continuously enriching facial gallery vectors with zero human effort."""

    def __init__(
        self,
        min_match_threshold: float = 0.82,
        replacement_margin: float = 1.20,
        fqa: FaceQualityAssessor | None = None,
        gallery_manager: GalleryManager | None = None,
    ) -> None:
        """Initialize the Biometric Harvester Agent.

        Args:
            min_match_threshold: Minimum cosine similarity against ground truth required to prevent identity drift.
            replacement_margin: Ratio (1.20 = 20%) by which a new crop must exceed an existing asset's quality to overwrite.
            fqa: FaceQualityAssessor instance.
            gallery_manager: GalleryManager storage and drift enforcement engine.
        """
        self.min_match_threshold = min_match_threshold
        self.replacement_margin = replacement_margin
        self.fqa = fqa or FaceQualityAssessor()
        self.gallery_manager = gallery_manager or GalleryManager(
            min_match_threshold=min_match_threshold,
            replacement_margin=replacement_margin,
        )

    def evaluate_and_harvest(
        self,
        student_id: str,
        match_confidence: float,
        face_crop: Any,
        landmarks: list[tuple[float, float]] | None = None,
        existing_assets: list[FaceAsset] | None = None,
        embedding: list[float] | None = None,
    ) -> HarvestDecision:
        """Autonomously audits a live face crop and harvests it into the student's multi-angle gallery.

        "Why hire photographers? When a student turns their head during a lecture, this function
        detects the sharp angle, verifies their identity with high confidence (>= 0.82), and records
        their new biometric profile automatically."

        Args:
            student_id: The ID of the recognized student.
            match_confidence: Biometric match confidence against reference vectors.
            face_crop: Raw RGB/BGR cropped image array.
            landmarks: 5-point facial landmarks (left_eye, right_eye, nose, left_mouth, right_mouth).
            existing_assets: Current list of FaceAsset objects in the student's gallery.
            embedding: 512-d feature vector extracted from this crop.

        Returns:
            HarvestDecision detailing whether a new asset was stored and the diagnostic rationale.
        """
        if face_crop is None:
            return HarvestDecision(
                harvested=False,
                slot=None,
                quality_score=0.0,
                fqa_result=None,
                message="No face crop image provided",
            )

        # 1. Identity Drift Guardrail check
        if match_confidence < self.min_match_threshold:
            msg = (
                f"Harvest rejected: match confidence ({match_confidence:.3f}) is below "
                f"drift guardrail threshold ({self.min_match_threshold:.2f})."
            )
            return HarvestDecision(
                harvested=False,
                slot=None,
                quality_score=0.0,
                fqa_result=None,
                message=msg,
            )

        # 2. Face Quality Assessment (FQA)
        fqa_result = self.fqa.evaluate(face_crop, landmarks=landmarks)
        if not fqa_result.is_valid:
            reasons = ", ".join(fqa_result.reasons)
            msg = f"Harvest rejected by FQA: {reasons} (sharpness={fqa_result.sharpness:.1f})"
            return HarvestDecision(
                harvested=False,
                slot=fqa_result.slot,
                quality_score=fqa_result.quality_score,
                fqa_result=fqa_result,
                message=msg,
            )

        # 3. Check Gallery slot rules and replacement threshold
        assets = existing_assets or []
        can_harvest, reason = self.gallery_manager.can_harvest(
            match_confidence=match_confidence,
            slot=fqa_result.slot,
            new_quality=fqa_result.quality_score,
            existing_assets=assets,
        )

        if not can_harvest:
            return HarvestDecision(
                harvested=False,
                slot=fqa_result.slot,
                quality_score=fqa_result.quality_score,
                fqa_result=fqa_result,
                message=f"Harvest skipped: {reason}",
            )

        # 4. Save crop image and create FaceAsset
        vector = embedding or [float(match_confidence)] * 128
        new_asset = self.gallery_manager.harvest(
            student_id=student_id,
            crop=face_crop,
            slot=fqa_result.slot,
            quality_score=fqa_result.quality_score,
            embedding=vector,
        )

        msg = (
            f"Successfully auto-harvested new '{fqa_result.slot}' biometric asset for student '{student_id}' "
            f"(Quality: {fqa_result.quality_score:.2f}, Sharpness: {fqa_result.sharpness:.1f}, Confidence: {match_confidence:.2f})."
        )
        return HarvestDecision(
            harvested=True,
            slot=fqa_result.slot,
            quality_score=fqa_result.quality_score,
            fqa_result=fqa_result,
            asset=new_asset,
            message=msg,
        )
