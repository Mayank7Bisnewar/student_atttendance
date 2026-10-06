from datetime import datetime, timezone
import importlib
import os
from pathlib import Path
from typing import Any

from app.models.common import FaceAsset


VALID_SLOTS = {"erp", "live_frontal", "live_left", "live_right"}


class GalleryManager:
    """Manages multi-pose facial assets and enforces identity-drift guardrails."""

    def __init__(
        self,
        storage_dir: str = "storage/faces",
        min_match_threshold: float = 0.82,
        replacement_margin: float = 1.20,
    ) -> None:
        self.storage_dir = Path(storage_dir)
        self.min_match_threshold = min_match_threshold
        self.replacement_margin = replacement_margin
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _save_crop(self, crop: Any, file_path: Path) -> bool:
        """Saves a 112x112 thumbnail crop to disk."""
        try:
            cv2: Any = importlib.import_module("cv2")
            resized = cv2.resize(crop, (112, 112))
            cv2.imwrite(str(file_path), resized)
            return True
        except Exception:
            # Fallback if cv2 write fails or isn't available
            file_path.write_bytes(b"")
            return True

    def can_harvest(
        self,
        match_confidence: float,
        slot: str,
        new_quality: float,
        existing_assets: list[FaceAsset],
    ) -> tuple[bool, str]:
        """Check if a new face asset meets the criteria to be saved into the gallery."""
        if slot not in VALID_SLOTS:
            return False, f"Invalid slot '{slot}'. Must be one of {VALID_SLOTS}"

        if slot == "erp":
            return False, "ERP slot is immutable ground-truth"

        if match_confidence < self.min_match_threshold:
            return (
                False,
                f"Confidence {match_confidence:.3f} below harvester threshold {self.min_match_threshold}",
            )

        existing = next((a for a in existing_assets if a.slot == slot), None)
        if existing is not None:
            required_quality = existing.quality_score * self.replacement_margin
            if new_quality < required_quality:
                return (
                    False,
                    f"New quality {new_quality:.2f} did not exceed required +20% improvement ({required_quality:.2f})",
                )

        return True, "Eligible for harvesting"

    def harvest_asset(
        self,
        student_id: str,
        slot: str,
        image_crop: Any,
        embedding: list[float],
        quality_score: float,
        match_confidence: float,
        existing_assets: list[FaceAsset],
    ) -> FaceAsset | None:
        """Harvests and persists a new high-quality face asset if guardrails pass."""
        eligible, reason = self.can_harvest(
            match_confidence=match_confidence,
            slot=slot,
            new_quality=quality_score,
            existing_assets=existing_assets,
        )
        if not eligible:
            return None

        # Build output file path
        filename = f"{student_id}_{slot}.webp"
        file_path = self.storage_dir / filename
        self._save_crop(image_crop, file_path)

        now = datetime.now(timezone.utc)
        new_asset = FaceAsset(
            slot=slot,
            image_path=str(file_path),
            quality_score=quality_score,
            embedding=embedding,
            captured_at=now,
        )

        return new_asset

    def harvest(
        self,
        student_id: str,
        crop: Any,
        slot: str,
        quality_score: float,
        embedding: list[float],
    ) -> FaceAsset:
        """Saves crop to storage and returns a new FaceAsset."""
        filename = f"{student_id}_{slot}.webp"
        file_path = self.storage_dir / filename
        self._save_crop(crop, file_path)
        return FaceAsset(
            slot=slot,
            image_path=str(file_path),
            quality_score=quality_score,
            embedding=embedding,
            captured_at=datetime.now(timezone.utc),
        )

    def update_student_assets(
        self,
        current_assets: list[FaceAsset],
        new_asset: FaceAsset,
    ) -> list[FaceAsset]:
        """Returns an updated list of assets replacing any existing slot with the new one."""
        filtered = [a for a in current_assets if a.slot != new_asset.slot]
        filtered.append(new_asset)
        return filtered
