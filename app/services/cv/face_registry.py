"""Face Registry and Identity Matching Module.

Stores enrolled student identities and their 512-dimensional ArcFace
biometric embeddings, and performs live identity matching against the gallery.
"""

from pathlib import Path
import logging
from typing import Any
import numpy as np

from app.services.cv.recognizer import cosine_similarity

logger = logging.getLogger(__name__)


class FaceRegistry:
    """Manages enrolled student faces and matches live embeddings against known identities."""

    def __init__(
        self,
        storage_dir: str = "storage/enrolled_faces",
        match_threshold: float = 0.50,
    ) -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.match_threshold = match_threshold
        self.enrolled: dict[str, list[float]] = {}
        self.load_all()

    def load_all(self) -> int:
        """Loads all enrolled identities and embeddings from disk."""
        self.enrolled.clear()
        for npy_file in self.storage_dir.glob("*.npy"):
            name = npy_file.stem
            try:
                embedding = np.load(str(npy_file)).tolist()
                self.enrolled[name] = embedding
            except Exception as e:
                logger.warning("Could not load face embedding for '%s': %s", name, e)
        return len(self.enrolled)

    def enroll(
        self,
        name: str,
        embedding: list[float],
        face_crop: Any = None,
    ) -> bool:
        """Registers a person with their name, embedding vector, and optional face crop."""
        clean_name = name.strip()
        if not clean_name or not embedding:
            return False

        # Store in-memory
        self.enrolled[clean_name] = embedding

        # Persist 512-D embedding as .npy
        npy_path = self.storage_dir / f"{clean_name}.npy"
        np.save(str(npy_path), np.array(embedding, dtype=np.float32))

        # Save face image preview if provided
        if face_crop is not None:
            try:
                import cv2
                img_path = self.storage_dir / f"{clean_name}.jpg"
                cv2.imwrite(str(img_path), face_crop)
            except Exception as e:
                logger.warning("Could not save face preview image for '%s': %s", clean_name, e)

        logger.info("Successfully enrolled student: '%s'", clean_name)
        return True

    def identify(self, embedding: list[float] | None) -> tuple[str, float]:
        """Matches a live face embedding against all enrolled students.

        Returns:
            (name, similarity_score) if score >= match_threshold, else ("Unknown", score)
        """
        if not self.enrolled or not embedding:
            return ("Unknown", 0.0)

        best_name = "Unknown"
        best_score = 0.0

        for name, enrolled_emb in self.enrolled.items():
            score = cosine_similarity(embedding, enrolled_emb)
            if score > best_score:
                best_score = score
                if score >= self.match_threshold:
                    best_name = name

        return (best_name, round(best_score, 3))
