from contextlib import asynccontextmanager
import asyncio
import logging
from contextlib import suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.endpoints.resources import router as resources_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.websockets.routes import router as websocket_router
from app.core.config import Settings, get_settings
from app.core.enrollment_protection import (
    EnrollmentRateLimiter,
    EnrollmentRequestBodyLimitMiddleware,
)
from app.core.database import Database, lifespan_database
from app.models.common import Admin
from app.services.cv.recognizer import FaceRecognizer
from app.services.cv.attendance_scheduler import AttendanceScheduler
from app.services.timetable_expander import run_timetable_expander

logger = logging.getLogger(__name__)


def automatic_attendance_enabled(settings: Settings) -> bool:
    return (
        settings.cv_mode != "mock"
        and settings.face_recognition_validated
        and settings.face_liveness_validated
    )


async def ensure_initial_admin(database: Database, settings: Settings) -> None:
    """Create the configured first admin once, or fail with setup guidance."""
    email = settings.initial_admin_email.strip()
    if not email:
        if settings.database_mode == "mongodb" and not await database.find_many("admins"):
            raise RuntimeError(
                "Set INITIAL_ADMIN_EMAIL to a verified Google account before first startup"
            )
        return

    existing = await database.find_accounts_by_email(email)
    if existing:
        if len(existing) != 1 or existing[0].get("role") != "admin":
            raise RuntimeError(
                "INITIAL_ADMIN_EMAIL is already assigned to a non-admin account"
            )
        return

    admin = Admin(name=settings.initial_admin_name, email=email)
    await database.insert("admins", admin.model_dump())


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.cv_mode != "mock" and settings.database_mode != "mongodb":
        raise RuntimeError("Live attendance requires DATABASE_MODE=mongodb")
    async with lifespan_database(settings) as database:
        await ensure_initial_admin(database, settings)
        app.state.database = database
        app.state.enrollment_rate_limiter = EnrollmentRateLimiter()
        app.state.settings = settings
        app.state.automatic_attendance_enabled = automatic_attendance_enabled(settings)
        app.state.face_recognizer = FaceRecognizer(
            threshold=settings.face_match_threshold,
            margin=settings.face_match_margin,
            detector_model_path=settings.face_detector_model,
            recognizer_model_path=settings.face_recognizer_model,
            detection_threshold=settings.face_detection_threshold,
            min_face_size=settings.face_min_size,
        )
        scheduler = AttendanceScheduler(
            database,
            app.state.face_recognizer,
            automatic_attendance_enabled=automatic_attendance_enabled(settings),
        )
        app.state.attendance_scheduler = scheduler
        background_tasks = [
            asyncio.create_task(run_timetable_expander(database)),
            asyncio.create_task(scheduler.run()),
        ]
        if settings.cv_mode != "mock" and not app.state.automatic_attendance_enabled:
            logger.warning(
                "Automatic attendance is disabled until recognition and "
                "liveness validation are explicitly confirmed"
            )
        try:
            yield
        finally:
            for task in background_tasks:
                task.cancel()
            for task in background_tasks:
                with suppress(asyncio.CancelledError):
                    await task


openapi_tags = [
    {"name": "Health", "description": "Backend availability checks."},
    {"name": "Authentication", "description": "Google sign-in and account roles."},
    {"name": "Students", "description": "Student records and face embeddings."},
    {"name": "Teachers", "description": "Teacher records and assigned subjects."},
    {"name": "Admins", "description": "Administrator accounts."},
    {"name": "Classes", "description": "Class and subject records."},
    {"name": "Cameras", "description": "Camera source and location records."},
    {"name": "Sessions", "description": "Attendance session management."},
    {"name": "Attendance", "description": "Attendance records and results."},
    {"name": "Logs", "description": "System events and audit records."},
    {
        "name": "WebSockets",
        "description": "Realtime camera and attendance channels.",
    },
]

app = FastAPI(
    title=get_settings().app_name,
    version="1.0.0",
    lifespan=lifespan,
    openapi_tags=openapi_tags,
)
app.add_middleware(EnrollmentRequestBodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in get_settings().frontend_origins],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(resources_router)
app.include_router(auth_router)
app.include_router(websocket_router)


# checks the backend is running
@app.get("/health", tags=["Health"])
async def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "mode": settings.cv_mode,
        "automatic_attendance": (
            "enabled" if automatic_attendance_enabled(settings) else "disabled"
        ),
    }
