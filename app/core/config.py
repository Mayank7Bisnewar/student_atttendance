import os
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field, field_validator


class Settings(BaseModel):
    app_name: str = os.getenv("APP_NAME", "Smart Attendance API")
    mongodb_url: str = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
    db_name: str = os.getenv("DB_NAME", "smart_attendance")
    database_mode: str = os.getenv("DATABASE_MODE", "memory")
    firebase_project_id: str = os.getenv("FIREBASE_PROJECT_ID", "")
    initial_admin_email: str = os.getenv("INITIAL_ADMIN_EMAIL", "")
    initial_admin_name: str = os.getenv("INITIAL_ADMIN_NAME", "Administrator")
    frontend_origins: list[str] = Field(
        default_factory=lambda: os.getenv(
            "FRONTEND_ORIGINS", "http://localhost:4200"
        ).split(","),
        validate_default=True,
    )
    cv_mode: str = os.getenv("CV_MODE", "mock")
    camera_fps: int = int(os.getenv("CAMERA_FPS", "10"))
    attendance_cooldown_seconds: float = float(
        os.getenv("ATTENDANCE_COOLDOWN_SECONDS", "30")
    )
    face_detector_model: str = os.getenv(
        "FACE_DETECTOR_MODEL", "models/face_detection_yunet_2023mar.onnx"
    )
    face_recognizer_model: str = os.getenv(
        "FACE_RECOGNIZER_MODEL", "models/face_recognition_sface_2021dec.onnx"
    )
    face_photo_dir: str = os.getenv("FACE_PHOTO_DIR", "data/student_faces")
    face_match_threshold: float = float(os.getenv("FACE_MATCH_THRESHOLD", "0.363"))
    face_match_margin: float = float(os.getenv("FACE_MATCH_MARGIN", "0.05"))
    face_recognition_validated: bool = (
        os.getenv("FACE_RECOGNITION_VALIDATED", "false").strip().lower() == "true"
    )
    face_liveness_validated: bool = (
        os.getenv("FACE_LIVENESS_VALIDATED", "false").strip().lower() == "true"
    )
    face_detection_threshold: float = float(
        os.getenv("FACE_DETECTION_THRESHOLD", "0.85")
    )
    face_min_size: int = int(os.getenv("FACE_MIN_SIZE", "64"))

    @field_validator("frontend_origins")
    @classmethod
    def add_loopback_origin_aliases(cls, origins: list[str]) -> list[str]:
        expanded = list(origins)
        for origin in origins:
            parsed = urlsplit(origin.strip())
            if parsed.hostname not in {"localhost", "127.0.0.1"}:
                continue
            alias_host = "127.0.0.1" if parsed.hostname == "localhost" else "localhost"
            alias_netloc = alias_host
            if parsed.port is not None:
                alias_netloc += f":{parsed.port}"
            alias = urlunsplit(
                (parsed.scheme, alias_netloc, parsed.path, parsed.query, parsed.fragment)
            )
            if alias not in expanded:
                expanded.append(alias)
        return expanded


@lru_cache
def get_settings() -> Settings:
    return Settings()
