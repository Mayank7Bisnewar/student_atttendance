"""Face Recognition and Embedding Matching Module.

Supports:
1. Cosine similarity matching across enrolled single or multi-pose galleries.
2. Deep-learning ArcFace embedding extraction via InsightFace / ONNX Runtime.
"""

from math import sqrt
from typing import Any
import logging

logger = logging.getLogger(__name__)


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Calculates cosine similarity between two 1D numerical vectors."""
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sqrt(sum(value * value for value in left))
    right_norm = sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


class FaceRecognizer:
    """Matches face embeddings against enrolled candidate galleries and extracts ArcFace vectors."""

    def __init__(self, threshold: float = 0.65, model_name: str | None = None) -> None:
        self.threshold = threshold
        self.model_name = model_name
        self._embedding_model: Any = None

    def _get_embedding_model(self) -> Any:
        """Lazily loads InsightFace ArcFace embedding model."""
        if self._embedding_model is None:
            try:
                from insightface.app import FaceAnalysis

                app = FaceAnalysis(name=self.model_name or "buffalo_sc", providers=["CPUExecutionProvider"])
                app.prepare(ctx_id=0, det_size=(112, 112))
                self._embedding_model = app
            except Exception as e:
                logger.warning("Could not load InsightFace embedding model: %s", e)
        return self._embedding_model

    def extract_embedding(self, face_crop: Any) -> list[float] | None:
        """Extracts a 512-dimensional normalized ArcFace embedding from a face crop."""
        if face_crop is None:
            return None
        model = self._get_embedding_model()
        if model is None:
            return None
        try:
            faces = model.get(face_crop)
            if faces and hasattr(faces[0], "embedding"):
                return faces[0].embedding.tolist()
        except Exception as e:
            logger.warning("Failed to extract embedding from crop: %s", e)
        return None

    def match(
        self,
        embedding: list[float],
        candidates: dict[str, list[float] | list[list[float]]],
    ) -> tuple[str | None, float]:
        """Compares embedding against candidates.

        Supports candidate entries as either:
        - A single vector: list[float]
        - A multi-angle gallery list: list[list[float]]
        Computes max similarity across all pose assets for each student.
        """
        if not candidates or not embedding:
            return None, 0.0

        matches: list[tuple[str, float]] = []
        for student_id, vectors in candidates.items():
            if not vectors:
                continue

            # Determine whether single vector or list of vectors
            if isinstance(vectors[0], (int, float)):
                # Single vector
                score = cosine_similarity(embedding, vectors)  # type: ignore[arg-type]
            else:
                # Multi-pose gallery vectors
                scores = [
                    cosine_similarity(embedding, vec)
                    for vec in vectors
                    if isinstance(vec, list)
                ]
                score = max(scores) if scores else 0.0

            matches.append((student_id, score))

        if not matches:
            return None, 0.0

        best_student, best_score = max(matches, key=lambda item: item[1])
        return (best_student, best_score) if best_score >= self.threshold else (None, best_score)