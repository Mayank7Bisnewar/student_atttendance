import asyncio
import base64
import binascii
import csv
import hashlib
import re
import secrets
import shutil
import unicodedata
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from typing import Any, Literal, TypeVar, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.core.firebase_auth import (
    require_admin,
    require_admin_or_hod,
    require_attendance_viewer,
    require_student,
    require_student_roster_access,
    require_teacher,
    require_teacher_or_admin,
)
from app.core.enrollment_protection import MAX_ENROLLMENT_PHOTO_CHARS
from app.core.database import DuplicateRecordError
from app.models.common import (
    Attendance,
    AttendanceCreate,
    AcademicCalendarItem,
    AcademicCalendarItemCreate,
    Admin,
    AdminCreate,
    Camera,
    CameraCreate,
    Course,
    CourseCreate,
    Log,
    LogCreate,
    Hod,
    HodCreate,
    Session,
    SessionCreate,
    Student,
    StudentCreate,
    Teacher,
    TeacherCreate,
    TeacherCameraAssignment,
    TeacherCameraAvailability,
    TeacherSessionStart,
    TeacherStudentRoster,
    WeeklyTimetable,
    WeeklyTimetableCreate,
)
from app.services.cv.camera_stream import CameraStream
from app.services.timetable_expander import expand_timetables
from app.services.cv.recognizer import (
    ENROLLMENT_POSES,
    EnrollmentImageAnalysis,
    cosine_similarity,
)

router = APIRouter(prefix="/api/v1")
ModelT = TypeVar("ModelT", bound=BaseModel)
datetime_adapter = TypeAdapter(datetime)
# shortcut: process-local enrollment lock; use a shared database lock before multiple API workers.
face_enrollment_lock = asyncio.Lock()


class StudentEnrollmentPhoto(BaseModel):
    pose: Literal["left", "right", "center", "down", "up"]
    photo: str = Field(max_length=MAX_ENROLLMENT_PHOTO_CHARS)


class StudentPhotoEnrollment(BaseModel):
    challenge_id: str
    photos: list[StudentEnrollmentPhoto] = Field(min_length=5, max_length=5)


class EnrollmentPhotoValidationResult(BaseModel):
    valid: bool
    message: str
    next_step: int | None = None


class EnrollmentChallengeStep(BaseModel):
    challenge_id: str
    step_index: int = Field(ge=0, lt=5)
    photo: str = Field(max_length=MAX_ENROLLMENT_PHOTO_CHARS)


class EnrollmentChallenge(BaseModel):
    challenge_id: str
    poses: list[Literal["left", "right", "center", "down", "up"]]
    expires_at: datetime


async def require_student_enrollment_access(
    request: Request,
    account: dict[str, Any] = Depends(require_student),
) -> dict[str, Any]:
    retry_after = await request.app.state.enrollment_rate_limiter.retry_after(
        account["id"]
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many enrollment requests; try again later",
            headers={"Retry-After": str(retry_after)},
        )
    return account


class TimetableUpload(BaseModel):
    csv: str = Field(min_length=1, max_length=1_000_000)


class StudentRosterUpload(BaseModel):
    csv: str = Field(min_length=1, max_length=1_000_000)


class MobileCameraFrame(BaseModel):
    image: str = Field(min_length=1, max_length=2_800_000)


class AttendanceResult(BaseModel):
    student_id: str
    name: str
    roll_no: str
    status: str
    matched_slots: int
    confidence: float


class StudentAttendanceRecord(BaseModel):
    session_id: str
    date: date
    starts_at: datetime
    ends_at: datetime
    subject: str
    status: str
    confidence: float


class FaceEnrollmentFlag(BaseModel):
    id: str
    student_id: str
    matched_student_id: str
    similarity: float
    flagged_at: datetime
    status: str = "needs_review"


class FaceEnrollmentReview(BaseModel):
    decision: Literal["approve", "reject"]


def _as_dict(model: BaseModel, **kwargs: Any) -> dict[str, Any]:
    return model.model_dump(**kwargs)


def _department(resource: dict[str, Any], collection: str) -> str | None:
    return resource.get("department") or (
        resource.get("class_name") if collection == "students" else None
    )


async def _ensure_camera_not_in_active_session(
    request: Request, camera_id: str
) -> None:
    sessions = await request.app.state.database.find_many(
        "sessions", {"camera_id": camera_id, "active": True}
    )
    if sessions:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A camera assigned to an active or scheduled session cannot be changed",
        )


def _camera_has_frame(source: str) -> bool:
    stream = CameraStream(source).start()
    try:
        return stream.is_opened and next(stream.frames(), None) is not None
    finally:
        stream.stop()


async def _get_teacher_camera(
    request: Request,
    account: dict[str, Any],
    camera_id: str,
    class_name: str,
    semester: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    database = request.app.state.database
    teacher = await database.find_one("teachers", {"id": account["id"]})
    if not teacher or not teacher.get("department"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account must be assigned a department before attendance can be managed",
        )
    camera = await database.find_one("cameras", {"id": camera_id})
    if (
        camera is None
        or camera.get("department") != teacher["department"]
        or camera.get("class_name") != class_name
        or camera.get("semester") != semester
    ):
        raise HTTPException(status_code=404, detail="Assigned classroom camera not found")
    return teacher, camera


async def _create_resource(request: Request, collection: str, resource: ModelT) -> ModelT:
    resource_data = _as_dict(resource)
    await _ensure_unique_account_email(request, collection, resource_data.get("email"))
    try:
        await request.app.state.database.insert(collection, resource_data)
    except DuplicateRecordError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A record with the same unique key already exists",
        ) from error
    return resource


async def _list_resources(
    request: Request, collection: str, model: type[ModelT]
) -> list[ModelT]:
    """Return all resources in a collection as validated response models."""
    return [
        model(**item)
        for item in await request.app.state.database.find_many(collection)
    ]


async def _get_resource(
    request: Request, collection: str, resource_id: str, model: type[ModelT]
) -> ModelT:
    resource_data = await request.app.state.database.find_one(
        collection, {"id": resource_id}
    )
    if resource_data is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    return model(**resource_data)


async def _delete_resource(request: Request, collection: str, resource_id: str) -> None:
    """Delete one resource or raise a consistent not-found response."""
    if not await request.app.state.database.delete(collection, resource_id):
        raise HTTPException(status_code=404, detail="Resource not found")


async def _update_resource(
    request: Request,
    collection: str,
    resource_id: str,
    payload: BaseModel,
    model: type[ModelT],
) -> ModelT:
    """Update a resource while keeping its identifier and creation timestamp."""
    current_resource = await _get_resource(request, collection, resource_id, model)
    updated_data = _as_dict(payload, exclude_unset=True)
    resource_data = _as_dict(current_resource)
    resource_data.update(updated_data)
    await _ensure_unique_account_email(
        request, collection, resource_data.get("email"), resource_id
    )
    resource_data["updated_at"] = datetime.now(timezone.utc)
    try:
        replaced = await request.app.state.database.replace(
            collection, resource_id, resource_data
        )
    except DuplicateRecordError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A record with the same unique key already exists",
        ) from error
    if not replaced:
        raise HTTPException(status_code=404, detail="Resource not found")
    return model(**resource_data)


async def _ensure_unique_account_email(
    request: Request,
    collection: str,
    email: str | None,
    current_id: str | None = None,
) -> None:
    account_collections = ("admins", "hods", "teachers", "students")
    if collection not in account_collections or email is None:
        return
    if not email.strip():
        raise HTTPException(status_code=422, detail="A valid school email is required")
    accounts = await request.app.state.database.find_accounts_by_email(email)
    if any(account.get("id") != current_id for account in accounts):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account already exists for this email",
        )


async def _ensure_session_available(
    request: Request, session_data: dict[str, Any], current_id: str | None = None
) -> None:
    starts_at = session_data["starts_at"]
    ends_at = session_data["ends_at"]
    existing_sessions = await request.app.state.database.find_many(
        "sessions", {"active": True}
    )
    if any(
        session.get("id") != current_id
        and (
            (
                session_data.get("camera_id")
                and session.get("camera_id") == session_data.get("camera_id")
            )
            or (
                session_data.get("teacher_id")
                and session.get("teacher_id") == session_data.get("teacher_id")
            )
        )
        and starts_at < session["ends_at"]
        and session["starts_at"] < ends_at
        for session in existing_sessions
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The teacher or camera already has an overlapping session",
        )


def register_crud(
    path: str,
    collection: str,
    model: type[ModelT],
    create_model: type[BaseModel],
    tag: str,
) -> None:
    """Register the standard create, read, update, and delete routes."""
    permission = {
        "students": require_student_roster_access,
        "teachers": require_admin_or_hod,
        "cameras": require_admin_or_hod,
        "sessions": require_attendance_viewer,
    }.get(collection, require_admin)
    response_exclude = (
        {"face_embeddings", "face_photo_paths"}
        if collection == "students"
        else None
    )
    response_model = (
        model | TeacherStudentRoster if collection == "students" else model
    )

    @router.post(
        path,
        response_model=model,
        response_model_exclude=response_exclude,
        status_code=status.HTTP_201_CREATED,
        tags=[tag],
    )
    async def create(
        request: Request,
        payload: create_model,  # type: ignore[valid-type]
        account: dict[str, Any] = Depends(permission),
    ) -> ModelT:  # type: ignore[valid-type]
        resource = model(**_as_dict(cast(BaseModel, payload)))
        if collection == "students" and not _as_dict(resource).get("email"):
            raise HTTPException(
                status_code=422,
                detail="Student email is required for approved account access",
            )
        if collection == "teachers" and not (
            _as_dict(resource).get("department") or ""
        ).strip():
            raise HTTPException(
                status_code=422, detail="A department is required for teacher access"
            )
        if collection == "sessions" and account.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Only administrators can schedule sessions")
        if collection == "students" and account.get("role") not in {"admin", "hod"}:
            raise HTTPException(status_code=403, detail="Only administrators and HODs can add students")
        if collection in {"students", "teachers", "cameras"} and account.get("role") == "hod":
            department = _as_dict(resource).get("department")
            if department != account.get("department"):
                raise HTTPException(status_code=403, detail="You can manage only your department")
        if collection == "cameras":
            await _ensure_camera_not_in_active_session(
                request, _as_dict(resource)["id"]
            )
        if (
            collection == "sessions"
            and account.get("role") == "teacher"
            and _as_dict(resource).get("teacher_id") != account.get("id")
        ):
            raise HTTPException(status_code=403, detail="Teachers can only schedule their own sessions")
        if collection == "sessions":
            await _ensure_session_available(request, _as_dict(resource))
        return await _create_resource(request, collection, resource)

    @router.get(
        path,
        response_model=list[response_model],
        response_model_exclude=response_exclude,
        tags=[tag],
    )  # type: ignore[valid-type]
    async def list_items(
        request: Request,
        account: dict[str, Any] = Depends(permission),
    ) -> list[ModelT] | list[TeacherStudentRoster]:
        resources = await _list_resources(request, collection, model)
        if account.get("role") == "hod":
            resources = [
                resource for resource in resources
                if _department(_as_dict(resource), collection)
                == account.get("department")
            ]
        elif account.get("role") == "teacher" and collection == "students":
            teacher = await request.app.state.database.find_one(
                "teachers", {"id": account["id"]}
            )
            department = (teacher or {}).get("department")
            resources = [
                resource for resource in resources
                if _department(_as_dict(resource), collection) == department
            ]
        if collection == "sessions" and account.get("role") == "teacher":
            resources = [
                resource for resource in resources if resource.teacher_id == account["id"]
            ]
        elif collection == "sessions" and account.get("role") == "hod":
            department_teachers = await request.app.state.database.find_many(
                "teachers", {"department": account.get("department")}
            )
            teacher_ids = {teacher["id"] for teacher in department_teachers}
            resources = [
                resource for resource in resources
                if resource.teacher_id in teacher_ids
            ]
        if account.get("role") == "teacher" and collection == "students":
            return [TeacherStudentRoster(**_as_dict(resource)) for resource in resources]
        return resources

    @router.get(
        f"{path}/{{item_id}}",
        response_model=response_model,
        response_model_exclude=response_exclude,
        tags=[tag],
    )
    async def get_item(
        request: Request,
        item_id: str,
        account: dict[str, Any] = Depends(permission),
    ) -> ModelT | TeacherStudentRoster:
        resource = await _get_resource(request, collection, item_id, model)
        if account.get("role") == "hod" and (
            _department(_as_dict(resource), collection) != account.get("department")
        ):
            raise HTTPException(status_code=404, detail="Resource not found")
        if account.get("role") == "teacher" and collection == "students":
            teacher = await request.app.state.database.find_one(
                "teachers", {"id": account["id"]}
            )
            department = (teacher or {}).get("department")
            if _department(_as_dict(resource), collection) != department:
                raise HTTPException(status_code=404, detail="Resource not found")
        if (
            collection == "sessions"
            and account.get("role") == "teacher"
            and _as_dict(resource).get("teacher_id") != account["id"]
        ):
            raise HTTPException(status_code=404, detail="Resource not found")
        if collection == "sessions" and account.get("role") == "hod":
            teacher = await request.app.state.database.find_one(
                "teachers", {"id": _as_dict(resource).get("teacher_id")}
            )
            if not teacher or teacher.get("department") != account.get("department"):
                raise HTTPException(status_code=404, detail="Resource not found")
        if account.get("role") == "teacher" and collection == "students":
            return TeacherStudentRoster(**_as_dict(resource))
        return resource

    @router.put(
        f"{path}/{{item_id}}",
        response_model=model,
        response_model_exclude=response_exclude,
        tags=[tag],
    )
    async def update(
        request: Request,
        item_id: str,
        payload: create_model,  # type: ignore[valid-type]
        account: dict[str, Any] = Depends(permission),
    ) -> ModelT:  # type: ignore[valid-type]
        if collection == "sessions" and account.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Only administrators can schedule sessions")
        if collection == "students" and not _as_dict(
            cast(BaseModel, payload)
        ).get("email"):
            raise HTTPException(
                status_code=422,
                detail="Student email is required for approved account access",
            )
        if collection == "teachers" and not (
            _as_dict(cast(BaseModel, payload)).get("department") or ""
        ).strip():
            raise HTTPException(
                status_code=422, detail="A department is required for teacher access"
            )
        current = await _get_resource(request, collection, item_id, model)
        if collection == "students" and account.get("role") not in {"admin", "hod"}:
            raise HTTPException(status_code=403, detail="Only administrators and HODs can update students")
        if account.get("role") == "hod" and (
            _department(_as_dict(current), collection) != account.get("department")
        ):
            raise HTTPException(status_code=404, detail="Resource not found")
        if account.get("role") == "hod" and (
            _as_dict(cast(BaseModel, payload)).get("department")
            != account.get("department")
        ):
            raise HTTPException(status_code=403, detail="You can manage only your department")
        if collection == "cameras":
            await _ensure_camera_not_in_active_session(request, item_id)
        if collection == "sessions":
            update_data = _as_dict(cast(BaseModel, payload))
            if account.get("role") == "teacher" and (
                _as_dict(current).get("teacher_id") != account["id"]
                or update_data.get("teacher_id") != account["id"]
            ):
                raise HTTPException(status_code=404, detail="Resource not found")
            await _ensure_session_available(
                request,
                {**_as_dict(current), **update_data},
                current_id=item_id,
            )
        return await _update_resource(
            request, collection, item_id, cast(BaseModel, payload), model
        )

    @router.delete(
        f"{path}/{{item_id}}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=[tag],
    )
    async def delete(
        request: Request,
        item_id: str,
        account: dict[str, Any] = Depends(permission),
    ) -> None:
        if collection == "sessions" and account.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Only administrators can schedule sessions")
        if collection == "students" and account.get("role") not in {"admin", "hod"}:
            raise HTTPException(status_code=403, detail="Only administrators and HODs can delete students")
        current = await request.app.state.database.find_one(collection, {"id": item_id})
        if current is not None and account.get("role") == "hod" and (
            _department(current, collection) != account.get("department")
        ):
            raise HTTPException(status_code=404, detail="Resource not found")
        if collection == "cameras":
            await _ensure_camera_not_in_active_session(request, item_id)
        enrollment = (
            await request.app.state.database.find_one(
                "face_enrollments", {"student_id": item_id}
            )
            if collection == "students"
            else None
        )
        if collection == "sessions" and account.get("role") == "teacher":
            session = await request.app.state.database.find_one(
                collection, {"id": item_id}
            )
            if session is None or session.get("teacher_id") != account["id"]:
                raise HTTPException(status_code=404, detail="Resource not found")
        await _delete_resource(request, collection, item_id)
        if enrollment:
            await request.app.state.database.delete("face_enrollments", enrollment["id"])
            photo_root = Path(request.app.state.settings.face_photo_dir).resolve()
            for relative_path in enrollment.get("photo_paths", []):
                photo_path = (photo_root / relative_path).resolve()
                try:
                    photo_path.relative_to(photo_root)
                except ValueError:
                    continue
                photo_path.unlink(missing_ok=True)
                if photo_path.parent.parent == photo_root:
                    shutil.rmtree(photo_path.parent, ignore_errors=True)
            shutil.rmtree(photo_root / item_id, ignore_errors=True)


# Register the same resource operations for each domain collection.
register_crud("/students", "students", Student, StudentCreate, "Students")
register_crud("/teachers", "teachers", Teacher, TeacherCreate, "Teachers")
register_crud("/hods", "hods", Hod, HodCreate, "HODs")
register_crud("/admins", "admins", Admin, AdminCreate, "Admins")
register_crud("/classes", "classes", Course, CourseCreate, "Classes")
register_crud("/cameras", "cameras", Camera, CameraCreate, "Cameras")
register_crud("/sessions", "sessions", Session, SessionCreate, "Sessions")
register_crud("/attendance", "attendance", Attendance, AttendanceCreate, "Attendance")
register_crud("/logs", "logs", Log, LogCreate, "Logs")


@router.get(
    "/teacher/cameras",
    response_model=list[TeacherCameraAssignment],
    tags=["Cameras"],
)
async def list_teacher_cameras(
    request: Request,
    class_name: str,
    semester: str,
    account: dict[str, Any] = Depends(require_teacher),
) -> list[TeacherCameraAssignment]:
    teacher = await request.app.state.database.find_one(
        "teachers", {"id": account["id"]}
    )
    if not teacher or not teacher.get("department"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account must be assigned a department before attendance can be managed",
        )
    cameras = await request.app.state.database.find_many(
        "cameras",
        {
            "department": teacher["department"],
            "class_name": class_name,
            "semester": semester,
        },
    )
    return [TeacherCameraAssignment(**camera) for camera in cameras]


@router.get(
    "/teacher/cameras/{camera_id}/status",
    response_model=TeacherCameraAvailability,
    tags=["Cameras"],
)
async def teacher_camera_status(
    request: Request,
    camera_id: str,
    class_name: str,
    semester: str,
    account: dict[str, Any] = Depends(require_teacher),
) -> TeacherCameraAvailability:
    _, camera = await _get_teacher_camera(
        request, account, camera_id, class_name, semester
    )
    online = await asyncio.to_thread(_camera_has_frame, camera.get("source", "0"))
    return TeacherCameraAvailability(
        camera_id=camera_id,
        online=online,
        message=(
            "Classroom camera is connected."
            if online
            else "Classroom camera is unavailable. Use this device's camera instead."
        ),
    )


@router.post(
    "/teacher/sessions",
    response_model=Session,
    status_code=status.HTTP_201_CREATED,
    tags=["Sessions"],
)
async def start_teacher_session(
    request: Request,
    payload: TeacherSessionStart,
    account: dict[str, Any] = Depends(require_teacher),
) -> Session:
    database = request.app.state.database
    teacher = await database.find_one("teachers", {"id": account["id"]})
    if not teacher or not teacher.get("department"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account must be assigned a department before attendance can be managed",
        )
    camera = None
    if payload.camera_id is not None:
        teacher, camera = await _get_teacher_camera(
            request,
            account,
            payload.camera_id,
            payload.class_name,
            payload.semester,
        )
    if payload.camera_source == "fixed":
        if camera is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Select an assigned camera for fixed-camera sessions",
            )
        if not await asyncio.to_thread(
            _camera_has_frame, camera.get("source", "0")
        ):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Classroom camera is unavailable. Select the mobile camera to continue.",
            )
    students = await database.find_many("students")
    roster_students = [
        student
        for student in students
        if student.get("status", "active") == "active"
        and (student.get("department") or student.get("class_name"))
        == teacher["department"]
    ]
    if not roster_students:
        raise HTTPException(
            status_code=404,
            detail="No active students are assigned to your department",
        )

    starts_at = datetime.now(timezone.utc)
    session = Session(
        subject_id=payload.subject_id,
        teacher_id=account["id"],
        camera_id=payload.camera_id,
        department=teacher["department"],
        attendance_scope="department",
        roster_student_ids=[student["id"] for student in roster_students],
        class_name=payload.class_name,
        semester=payload.semester,
        camera_source=payload.camera_source,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=8),
        active=True,
    )
    await _ensure_session_available(request, session.model_dump())
    await database.insert("sessions", session.model_dump())
    return session


@router.post(
    "/teacher/sessions/{session_id}/frames",
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Attendance"],
)
async def submit_mobile_camera_frame(
    request: Request,
    session_id: str,
    payload: MobileCameraFrame,
    account: dict[str, Any] = Depends(require_teacher),
) -> dict[str, bool]:
    session = await request.app.state.database.find_one(
        "sessions", {"id": session_id}
    )
    if session is None or session.get("teacher_id") != account["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.get("active") or session.get("camera_source") != "mobile":
        raise HTTPException(
            status_code=409, detail="Session is not accepting mobile camera frames"
        )

    prefix = "data:image/jpeg;base64,"
    if not payload.image.startswith(prefix):
        raise HTTPException(status_code=422, detail="A JPEG camera frame is required")
    try:
        image_bytes = base64.b64decode(payload.image[len(prefix):], validate=True)
    except binascii.Error as error:
        raise HTTPException(status_code=422, detail="Invalid JPEG camera frame") from error
    if not image_bytes or len(image_bytes) > 2_000_000:
        raise HTTPException(status_code=413, detail="Camera frame is too large")

    try:
        frame = await asyncio.to_thread(
            cv2.imdecode, np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
        )
    except cv2.error as error:
        raise HTTPException(
            status_code=422, detail="Invalid JPEG camera frame"
        ) from error
    if frame is None or frame.shape[0] * frame.shape[1] > 8_000_000:
        raise HTTPException(
            status_code=422,
            detail="Camera frame is invalid or exceeds the supported resolution",
        )
    request.app.state.attendance_scheduler.submit_mobile_frame(session_id, frame)
    return {"accepted": True}


@router.post(
    "/teacher/sessions/{session_id}/stop",
    response_model=Session,
    tags=["Sessions"],
)
async def stop_teacher_session(
    request: Request,
    session_id: str,
    account: dict[str, Any] = Depends(require_teacher),
) -> Session:
    database = request.app.state.database
    session = await database.find_one("sessions", {"id": session_id})
    if session is None or session.get("teacher_id") != account["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.get("active"):
        raise HTTPException(status_code=409, detail="Attendance session is already stopped")
    await request.app.state.attendance_scheduler.finalize_session(
        session, datetime.now(timezone.utc)
    )
    return Session(**session)


@router.post(
    "/sessions/{session_id}/students/{student_id}/manual-attendance",
    response_model=Attendance,
    status_code=status.HTTP_201_CREATED,
    tags=["Attendance"],
)
async def mark_manual_attendance(
    request: Request,
    session_id: str,
    student_id: str,
    account: dict[str, Any] = Depends(require_teacher_or_admin),
) -> Attendance:
    database = request.app.state.database
    session = await database.find_one("sessions", {"id": session_id})
    if session is None or (
        account.get("role") == "teacher" and session.get("teacher_id") != account["id"]
    ):
        raise HTTPException(status_code=404, detail="Session not found")
    student = await database.find_one("students", {"id": student_id})
    if student is None or student.get("status", "active") != "active":
        raise HTTPException(status_code=404, detail="Active student not found")
    teacher = await database.find_one("teachers", {"id": session.get("teacher_id")})
    if account.get("role") == "teacher" and (
        not teacher or not teacher.get("department")
    ):
        raise HTTPException(
            status_code=403,
            detail="Your account must be assigned a department before attendance can be managed",
        )
    if (
        account.get("role") == "teacher"
        and teacher
        and teacher.get("department")
        and (student.get("department") or student.get("class_name"))
        != teacher["department"]
    ):
        raise HTTPException(status_code=404, detail="Active student not found")
    existing = await database.find_one(
        "attendance", {"session_id": session_id, "student_id": student_id}
    )
    if existing and existing.get("status") == "present":
        raise HTTPException(
            status_code=409, detail="Attendance is already recorded for this student"
        )
    now = datetime.now(timezone.utc)
    if existing:
        existing.update(
            status="present",
            confidence=0.0,
            camera_id=session.get("camera_id"),
            source="manual",
            marked_by=account["id"],
            timestamp=now,
            updated_at=now,
        )
        await database.replace("attendance", existing["id"], existing)
        return Attendance(**existing)
    attendance = Attendance(
        session_id=session_id,
        student_id=student_id,
        status="present",
        confidence=0.0,
        camera_id=session.get("camera_id"),
        source="manual",
        marked_by=account["id"],
    )
    try:
        await database.insert("attendance", attendance.model_dump(mode="json"))
    except DuplicateRecordError as error:
        raise HTTPException(
            status_code=409, detail="Attendance is already recorded for this student"
        ) from error
    return attendance


def _can_manage_timetable(timetable: WeeklyTimetable, account: dict[str, Any]) -> bool:
    return account.get("role") == "admin"


@router.post(
    "/timetables",
    response_model=WeeklyTimetable,
    status_code=status.HTTP_201_CREATED,
    tags=["Sessions"],
)
async def create_timetable(
    request: Request,
    payload: WeeklyTimetableCreate,
    account: dict[str, Any] = Depends(require_admin),
) -> WeeklyTimetable:
    timetable = WeeklyTimetable(
        **payload.model_dump(),
        owner_id=account["id"],
        owner_role=account["role"],
    )
    await request.app.state.database.insert(
        "timetables", timetable.model_dump(mode="json")
    )
    await expand_timetables(request.app.state.database)
    return timetable


@router.get(
    "/timetables",
    response_model=list[WeeklyTimetable],
    tags=["Sessions"],
)
async def list_timetables(
    request: Request,
    account: dict[str, Any] = Depends(require_admin),
) -> list[WeeklyTimetable]:
    records = await request.app.state.database.find_many("timetables")
    return [WeeklyTimetable(**record) for record in records]


@router.put(
    "/timetables/{timetable_id}",
    response_model=WeeklyTimetable,
    tags=["Sessions"],
)
async def update_timetable(
    request: Request,
    timetable_id: str,
    payload: WeeklyTimetableCreate,
    account: dict[str, Any] = Depends(require_admin),
) -> WeeklyTimetable:
    database = request.app.state.database
    record = await database.find_one("timetables", {"id": timetable_id})
    if record is None:
        raise HTTPException(status_code=404, detail="Timetable not found")
    current = WeeklyTimetable(**record)
    if not _can_manage_timetable(current, account):
        raise HTTPException(status_code=404, detail="Timetable not found")

    updated = WeeklyTimetable(
        **payload.model_dump(),
        id=current.id,
        owner_id=current.owner_id,
        owner_role=current.owner_role,
        created_at=current.created_at,
    )
    now = datetime.now(timezone.utc)
    existing_sessions = await database.find_many(
        "sessions", {"timetable_id": timetable_id}
    )
    removable_ids = []
    for session in existing_sessions:
        starts_at = session["starts_at"]
        if starts_at > now and (
            session.get("active")
            or session.get("subject_id")
            or await database.find_one("attendance", {"session_id": session["id"]})
        ):
            local_date = starts_at.astimezone(
                ZoneInfo(updated.timezone)
            ).date()
            excluded_by_rule = (
                local_date < updated.starts_on
                or (updated.ends_on is not None and local_date > updated.ends_on)
                or local_date.weekday() not in updated.weekdays
                or local_date in updated.holidays
            )
            if excluded_by_rule:
                raise HTTPException(
                    status_code=409,
                    detail="A rule cannot exclude an assigned future session",
                )
        elif starts_at > now and not session.get("active") and not session.get("subject_id"):
            removable_ids.append(session["id"])
    if not await database.replace(
        "timetables", timetable_id, updated.model_dump(mode="json")
    ):
        raise HTTPException(status_code=404, detail="Timetable not found")
    for session_id in removable_ids:
        await database.delete("sessions", session_id)
    await expand_timetables(database)
    return updated


@router.delete(
    "/timetables/{timetable_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Sessions"],
)
async def delete_timetable(
    request: Request,
    timetable_id: str,
    account: dict[str, Any] = Depends(require_admin),
) -> None:
    database = request.app.state.database
    record = await database.find_one("timetables", {"id": timetable_id})
    if record is None:
        raise HTTPException(status_code=404, detail="Timetable not found")
    timetable = WeeklyTimetable(**record)
    if not _can_manage_timetable(timetable, account):
        raise HTTPException(status_code=404, detail="Timetable not found")
    sessions = await database.find_many("sessions", {"timetable_id": timetable_id})
    if not await database.delete("timetables", timetable_id):
        raise HTTPException(status_code=404, detail="Timetable not found")
    for session in sessions:
        if (
            not session.get("active")
            and not session.get("subject_id")
            and not await database.find_one(
                "attendance", {"session_id": session["id"]}
            )
        ):
            await database.delete("sessions", session["id"])


def _calendar_item_in_scope(
    item: dict[str, Any], account: dict[str, Any]
) -> bool:
    return account.get("role") == "admin" or item.get("department") == account.get(
        "department"
    )


@router.get(
    "/academic-calendar",
    response_model=list[AcademicCalendarItem],
    tags=["Academic calendar"],
)
async def list_academic_calendar(
    request: Request,
    account: dict[str, Any] = Depends(require_admin_or_hod),
) -> list[AcademicCalendarItem]:
    records = await request.app.state.database.find_many("academic_calendar")
    if account.get("role") == "hod":
        records = [
            item for item in records
            if item.get("department") in {None, account.get("department")}
        ]
    return [AcademicCalendarItem(**item) for item in records]


@router.get(
    "/academic-calendar/me",
    response_model=list[AcademicCalendarItem],
    tags=["Academic calendar"],
)
async def my_academic_calendar(
    request: Request,
    account: dict[str, Any] = Depends(require_student),
) -> list[AcademicCalendarItem]:
    student = await request.app.state.database.find_one(
        "students", {"id": account["id"]}
    )
    department = (student or {}).get("department") or (student or {}).get("class_name")
    records = await request.app.state.database.find_many("academic_calendar")
    records = [
        item for item in records
        if item.get("department") in {None, department}
    ]
    return [AcademicCalendarItem(**item) for item in records]


@router.post(
    "/academic-calendar",
    response_model=AcademicCalendarItem,
    status_code=status.HTTP_201_CREATED,
    tags=["Academic calendar"],
)
async def create_academic_calendar_item(
    request: Request,
    payload: AcademicCalendarItemCreate,
    account: dict[str, Any] = Depends(require_admin_or_hod),
) -> AcademicCalendarItem:
    data = payload.model_dump()
    if account.get("role") == "hod":
        if data.get("department") not in {None, account.get("department")}:
            raise HTTPException(status_code=403, detail="You can manage only your department")
        data["department"] = account["department"]
    item = AcademicCalendarItem(**data, owner_id=account["id"])
    await request.app.state.database.insert(
        "academic_calendar", item.model_dump(mode="json")
    )
    return item


@router.put(
    "/academic-calendar/{item_id}",
    response_model=AcademicCalendarItem,
    tags=["Academic calendar"],
)
async def update_academic_calendar_item(
    request: Request,
    item_id: str,
    payload: AcademicCalendarItemCreate,
    account: dict[str, Any] = Depends(require_admin_or_hod),
) -> AcademicCalendarItem:
    database = request.app.state.database
    current = await database.find_one("academic_calendar", {"id": item_id})
    if current is None or not _calendar_item_in_scope(current, account):
        raise HTTPException(status_code=404, detail="Calendar item not found")
    data = payload.model_dump()
    if account.get("role") == "hod":
        if data.get("department") not in {None, account.get("department")}:
            raise HTTPException(status_code=403, detail="You can manage only your department")
        data["department"] = account["department"]
    updated = AcademicCalendarItem(
        **data,
        id=item_id,
        owner_id=current["owner_id"],
        created_at=current["created_at"],
    )
    if not await database.replace(
        "academic_calendar", item_id, updated.model_dump(mode="json")
    ):
        raise HTTPException(status_code=404, detail="Calendar item not found")
    return updated


@router.delete(
    "/academic-calendar/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Academic calendar"],
)
async def delete_academic_calendar_item(
    request: Request,
    item_id: str,
    account: dict[str, Any] = Depends(require_admin_or_hod),
) -> None:
    database = request.app.state.database
    current = await database.find_one("academic_calendar", {"id": item_id})
    if current is None or not _calendar_item_in_scope(current, account):
        raise HTTPException(status_code=404, detail="Calendar item not found")
    await database.delete("academic_calendar", item_id)


@router.get(
    "/students/me/profile",
    response_model=Student,
    tags=["Students"],
)
async def my_student_profile(
    request: Request,
    account: dict[str, Any] = Depends(require_student),
) -> Student:
    student = await request.app.state.database.find_one(
        "students", {"id": account["id"]}
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Student record not found")
    return Student(**student)


@router.get(
    "/students/me/attendance",
    response_model=list[StudentAttendanceRecord],
    tags=["Attendance"],
)
async def my_attendance(
    request: Request,
    starts_on: date | None = None,
    ends_on: date | None = None,
    account: dict[str, Any] = Depends(require_student),
) -> list[StudentAttendanceRecord]:
    if starts_on and ends_on and ends_on < starts_on:
        raise HTTPException(status_code=422, detail="End date must be on or after start date")
    database = request.app.state.database
    student = await database.find_one("students", {"id": account["id"]})
    if student is None:
        raise HTTPException(status_code=404, detail="Student record not found")
    department = student.get("department") or student.get("class_name")
    attendance = await database.find_many("attendance", {"student_id": account["id"]})
    present_by_session = {record["session_id"]: record for record in attendance}
    sessions = await database.find_many("sessions")
    records: list[StudentAttendanceRecord] = []
    for session in sessions:
        session_date = session["starts_at"].astimezone(
            ZoneInfo("Asia/Kolkata")
        ).date()
        if (starts_on and session_date < starts_on) or (ends_on and session_date > ends_on):
            continue
        teacher = await database.find_one("teachers", {"id": session.get("teacher_id")})
        teacher_department = (teacher or {}).get("department")
        if department and teacher_department and department != teacher_department:
            continue
        attendance_record = present_by_session.get(session["id"])
        records.append(
            StudentAttendanceRecord(
                session_id=session["id"],
                date=session_date,
                starts_at=session["starts_at"],
                ends_at=session["ends_at"],
                subject=session.get("subject_id") or "",
                status=(
                    attendance_record.get("status", "present")
                    if attendance_record
                    else "pending"
                    if session.get("active")
                    else "review"
                ),
                confidence=(
                    float(attendance_record.get("confidence", 0))
                    if attendance_record
                    else 0
                ),
            )
        )
    return sorted(records, key=lambda record: (record.date, record.subject), reverse=True)


@router.get(
    "/face-enrollment-flags",
    response_model=list[FaceEnrollmentFlag],
    tags=["Students"],
)
async def list_face_enrollment_flags(
    request: Request,
    account: dict[str, Any] = Depends(require_admin),
) -> list[FaceEnrollmentFlag]:
    records = await request.app.state.database.find_many(
        "face_enrollment_flags", {"status": "needs_review"}
    )
    return [FaceEnrollmentFlag(**item) for item in records]


@router.post(
    "/face-enrollment-flags/{flag_id}/review",
    response_model=FaceEnrollmentFlag,
    tags=["Students"],
)
async def review_face_enrollment_flag(
    request: Request,
    flag_id: str,
    payload: FaceEnrollmentReview,
    account: dict[str, Any] = Depends(require_admin),
) -> FaceEnrollmentFlag:
    database = request.app.state.database
    flag = await database.find_one("face_enrollment_flags", {"id": flag_id})
    if flag is None:
        raise HTTPException(status_code=404, detail="Review flag not found")
    flag["status"] = "approved" if payload.decision == "approve" else "rejected"
    flag["reviewed_by"] = account["id"]
    flag["reviewed_at"] = datetime.now(timezone.utc)
    if payload.decision == "approve":
        exception_id = f"{flag['student_id']}:{flag['matched_student_id']}"
        if not await database.find_one(
            "face_enrollment_exceptions", {"id": exception_id}
        ):
            await database.insert(
                "face_enrollment_exceptions",
                {
                    "id": exception_id,
                    "student_id": flag["student_id"],
                    "matched_student_id": flag["matched_student_id"],
                    "approved_by": account["id"],
                    "approved_at": flag["reviewed_at"],
                },
            )
    await database.replace("face_enrollment_flags", flag_id, flag)
    return FaceEnrollmentFlag(**flag)


@router.post(
    "/students/enroll",
    dependencies=[Depends(require_admin_or_hod)],
    tags=["Students"],
)
async def enroll_student() -> None:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Face enrollment must be completed by the student through the live camera challenge",
    )


@router.get(
    "/students/me/enrollment",
    tags=["Students"],
)
async def my_enrollment_status(
    request: Request,
    account: dict[str, Any] = Depends(require_student),
) -> dict[str, Any]:
    enrollment = await request.app.state.database.find_one(
        "face_enrollments", {"student_id": account["id"]}
    )
    return {
        "enrolled": enrollment is not None,
        "photo_count": len(enrollment.get("photo_paths", [])) if enrollment else 0,
    }


@router.post(
    "/students/me/enrollment/challenge",
    response_model=EnrollmentChallenge,
    tags=["Students"],
)
async def start_my_enrollment_challenge(
    request: Request,
    account: dict[str, Any] = Depends(require_student_enrollment_access),
) -> EnrollmentChallenge:
    database = request.app.state.database
    enrollment = await database.find_one("face_enrollments", {"student_id": account["id"]})
    if enrollment is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This student already has enrollment photos",
        )
    now = datetime.now(timezone.utc)
    challenge_id = str(uuid4())
    poses = secrets.SystemRandom().sample(ENROLLMENT_POSES, k=len(ENROLLMENT_POSES))
    expires_at = now + timedelta(minutes=5)
    for previous in await database.find_many(
        "face_enrollment_challenges", {"student_id": account["id"]}
    ):
        if previous.get("status") == "active":
            previous["status"] = "superseded"
            await database.replace(
                "face_enrollment_challenges", previous["id"], previous
            )
    await database.insert(
        "face_enrollment_challenges",
        {
            "id": challenge_id,
            "student_id": account["id"],
            "poses": poses,
            "next_step": 0,
            "photo_digests": [""] * len(poses),
            "status": "active",
            "created_at": now,
            "expires_at": expires_at,
        },
    )
    return EnrollmentChallenge(
        challenge_id=challenge_id, poses=poses, expires_at=expires_at
    )


@router.post(
    "/students/me/enrollment/challenge/step",
    response_model=EnrollmentPhotoValidationResult,
    tags=["Students"],
)
async def validate_my_enrollment_challenge_step(
    request: Request,
    payload: EnrollmentChallengeStep,
    account: dict[str, Any] = Depends(require_student_enrollment_access),
) -> EnrollmentPhotoValidationResult:
    database = request.app.state.database
    challenge = await database.find_one(
        "face_enrollment_challenges",
        {"id": payload.challenge_id, "student_id": account["id"]},
    )
    now = datetime.now(timezone.utc)
    if challenge is None:
        raise HTTPException(status_code=404, detail="Enrollment challenge not found")
    if challenge["status"] != "active" or challenge["expires_at"] <= now:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Enrollment challenge expired; start a new capture",
        )
    if payload.step_index != challenge["next_step"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Capture the current challenge step in order",
        )

    try:
        image_bytes = _decode_enrollment_photo(payload.photo)
        await asyncio.to_thread(
            request.app.state.face_recognizer.validate_enrollment_photo,
            image_bytes,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        return EnrollmentPhotoValidationResult(valid=False, message=str(error))
    advanced = await database.advance_face_enrollment_challenge(
        payload.challenge_id,
        account["id"],
        payload.step_index,
        hashlib.sha256(image_bytes).hexdigest(),
        now,
    )
    if not advanced:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This challenge step was already used; restart the capture",
        )
    return EnrollmentPhotoValidationResult(
        valid=True,
        message="Photo accepted.",
        next_step=payload.step_index + 1,
    )


@router.post(
    "/students/me/enroll",
    status_code=status.HTTP_201_CREATED,
    tags=["Students"],
)
async def enroll_my_photos(
    request: Request,
    payload: StudentPhotoEnrollment,
    account: dict[str, Any] = Depends(require_student_enrollment_access),
) -> dict[str, Any]:
    enrollment = await request.app.state.database.find_one(
        "face_enrollments", {"student_id": account["id"]}
    )
    if enrollment is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This student already has enrollment photos",
        )
    challenge = await request.app.state.database.find_one(
        "face_enrollment_challenges",
        {"id": payload.challenge_id, "student_id": account["id"]},
    )
    if challenge is None or challenge["status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Enrollment challenge is unavailable; start a new capture",
        )
    await _save_student_photos(
        request, account["id"], account["name"], challenge, payload.photos
    )
    return {"enrolled": True, "photo_count": len(payload.photos)}


async def _save_student_photos(
    request: Request,
    student_id: str,
    student_name: str,
    challenge: dict[str, Any],
    photos: list[StudentEnrollmentPhoto],
) -> None:
    if len(photos) != len(ENROLLMENT_POSES):
        raise HTTPException(status_code=422, detail="Exactly five guided photos are required")
    database = request.app.state.database
    recognizer = request.app.state.face_recognizer
    photo_root = Path(request.app.state.settings.face_photo_dir).resolve()
    if challenge["next_step"] != len(ENROLLMENT_POSES):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Complete every camera challenge step before submitting",
        )
    expected_poses = challenge["poses"]
    if [photo.pose for photo in photos] != expected_poses:
        raise HTTPException(
            status_code=422, detail="Photos must match the randomized challenge order"
        )

    analyses: dict[str, EnrollmentImageAnalysis] = {}
    photo_digests: list[str] = []
    for index, photo in enumerate(photos, start=1):
        pose = photo.pose
        label = f"Photo {index} ({pose})"
        try:
            image_bytes = _decode_enrollment_photo(photo.photo)
            photo_digests.append(hashlib.sha256(image_bytes).hexdigest())
            analysis = recognizer.analyze_enrollment_image(image_bytes)
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(
                status_code=422, detail=f"{label}: {error}"
            ) from error
        analyses[pose] = analysis

    if photo_digests != challenge["photo_digests"]:
        raise HTTPException(
            status_code=422,
            detail="Captured photos changed; restart the camera challenge",
        )
    now = datetime.now(timezone.utc)
    consumed = await database.consume_face_enrollment_challenge(
        challenge["id"], student_id, photo_digests, now
    )
    if not consumed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Enrollment challenge expired or was already used",
        )

    embeddings = [analyses[pose].embedding for pose in ENROLLMENT_POSES]
    normalized_photos = [analyses[pose].normalized_image for pose in ENROLLMENT_POSES]

    async with face_enrollment_lock:
        existing_enrollments = await database.find_many("face_enrollments")
        threshold = float(getattr(recognizer, "threshold", 1.0))
        for existing in existing_enrollments:
            if existing.get("student_id") == student_id:
                continue
            if await database.find_one(
                "face_enrollment_exceptions",
                {
                    "student_id": student_id,
                    "matched_student_id": existing.get("student_id"),
                },
            ):
                continue
            scores = [
                cosine_similarity(new_embedding, known_embedding)
                for new_embedding in embeddings
                for known_embedding in existing.get("embeddings", [])
            ]
            best_score = max(scores, default=-1.0)
            if best_score >= threshold:
                flag = {
                    "id": str(uuid4()),
                    "student_id": student_id,
                    "matched_student_id": existing["student_id"],
                    "similarity": best_score,
                    "flagged_at": datetime.now(timezone.utc),
                    "status": "needs_review",
                }
                await database.insert("face_enrollment_flags", flag)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This face may already be enrolled. Enrollment was blocked and flagged for administrator review.",
                )

        name_slug = _student_photo_slug(student_name)
        student_dir_name = f"{name_slug}_{uuid4()}"
        student_dir = photo_root / student_dir_name
        photo_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        photo_root.chmod(0o700)
        student_dir.mkdir(mode=0o700, exist_ok=False)
        relative_paths: list[str] = []
        try:
            for index, image_bytes in enumerate(normalized_photos, start=1):
                relative_path = Path(student_dir_name) / f"{name_slug}_{index:03}.jpg"
                image_path = photo_root / relative_path
                image_path.write_bytes(image_bytes)
                image_path.chmod(0o600)
                relative_paths.append(relative_path.as_posix())

            enrollment = {
                "id": student_id,
                "student_id": student_id,
                "embeddings": embeddings,
                "photo_paths": relative_paths,
                "model_version": recognizer.model_version,
                "enrolled_at": datetime.now(timezone.utc),
            }
            await database.insert("face_enrollments", enrollment)
        except DuplicateRecordError as error:
            shutil.rmtree(student_dir, ignore_errors=True)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This student already has enrollment photos",
            ) from error
        except Exception:
            shutil.rmtree(student_dir, ignore_errors=True)
            raise


def _student_photo_slug(name: str) -> str:
    normalized_name = unicodedata.normalize("NFKC", name)
    slug = re.sub(r"[\W_]+", "-", normalized_name, flags=re.UNICODE)
    return slug.strip("-").lower()[:48].strip("-") or "student"


def _decode_enrollment_photo(photo: str) -> bytes:
    if len(photo) > 8_000_000:
        raise HTTPException(status_code=413, detail="Each photo must be under 6 MB")
    encoded = photo
    if photo.startswith("data:"):
        header, separator, encoded = photo.partition(",")
        if not separator or ";base64" not in header or not header.startswith("data:image/"):
            raise HTTPException(
                status_code=422, detail="Photos must be base64-encoded images"
            )
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise HTTPException(status_code=422, detail="A photo is not valid base64") from error
    if len(image_bytes) > 6 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Each photo must be under 6 MB")
    return image_bytes


@router.post(
    "/students/import",
    response_model=list[Student],
    status_code=status.HTTP_201_CREATED,
    tags=["Students"],
)
async def import_students(
    request: Request,
    payload: StudentRosterUpload,
    account: dict[str, Any] = Depends(require_admin_or_hod),
) -> list[Student]:
    reader = csv.DictReader(StringIO(payload.csv))
    if reader.fieldnames is None:
        raise HTTPException(status_code=422, detail="CSV headers are required")

    headers = [header.strip().lstrip("\ufeff") for header in reader.fieldnames]
    reader.fieldnames = headers
    required_headers = {"name", "roll_no", "department", "email"}
    allowed_headers = required_headers | {
        "class_name",
        "father_name",
        "gender",
        "age",
        "year",
        "semester",
        "mobile_no",
        "address",
        "status",
    }
    if len(headers) != len(set(headers)):
        raise HTTPException(status_code=422, detail="CSV headers must be unique")
    if not required_headers.issubset(headers):
        raise HTTPException(
            status_code=422,
            detail="CSV headers must include name, roll_no, department, email",
        )
    unknown_headers = set(headers) - allowed_headers
    if unknown_headers:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown CSV columns: {', '.join(sorted(unknown_headers))}",
        )

    database = request.app.state.database
    students: list[Student] = []
    seen_emails: set[str] = set()
    seen_rolls: set[tuple[str, str]] = set()
    existing_emails: set[str] = set()
    existing_ids: set[str] = set()
    for existing_account in await database.find_many("accounts"):
        existing_id = existing_account.get("id")
        if isinstance(existing_id, str):
            existing_ids.add(existing_id)
        existing_email = (
            existing_account.get("email_normalized") or existing_account.get("email")
        )
        if isinstance(existing_email, str):
            existing_emails.add(existing_email.strip().casefold())
    existing_rolls = {
        (student.get("class_name"), student.get("roll_no"))
        for student in await database.find_many("students")
    }
    for row in reader:
        row_number = reader.line_num
        if row_number > 1001:
            raise HTTPException(
                status_code=413, detail="A student import may contain at most 1000 rows"
            )
        if None in row:
            raise HTTPException(
                status_code=422, detail=f"Row {row_number}: too many CSV values"
            )
        row_data = {
            key: (value or "").strip()
            for key, value in row.items()
            if key is not None
        }
        if not any(row_data.values()):
            continue
        if account.get("role") == "hod":
            department = row_data.get("department") or account.get("department", "")
            if department != account.get("department"):
                raise HTTPException(
                    status_code=403,
                    detail=f"Row {row_number}: you can import students only into your department",
                )
            row_data["department"] = department
        missing_fields = [
            field
            for field in ("name", "roll_no", "department", "email")
            if not row_data.get(field)
        ]
        if missing_fields:
            raise HTTPException(
                status_code=422,
                detail=f"Row {row_number}: required values missing for {', '.join(missing_fields)}",
            )
        row_data["class_name"] = row_data.get("class_name") or row_data["department"]
        row_data["status"] = row_data.get("status") or "active"
        row_data = {key: value or None for key, value in row_data.items()}
        row_data["status"] = row_data["status"] or "active"

        try:
            student = Student(**row_data)
        except ValidationError as error:
            details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors()
            )
            raise HTTPException(
                status_code=422, detail=f"Row {row_number}: {details}"
            ) from error

        email = (student.email or "").strip().casefold()
        if email in existing_emails or email in seen_emails:
            raise HTTPException(
                status_code=409, detail=f"Row {row_number}: duplicate student email"
            )
        seen_emails.add(email)
        while student.id in existing_ids:
            student.id = str(uuid4())
        existing_ids.add(student.id)

        roll_key = (student.class_name, student.roll_no)
        if roll_key in existing_rolls or roll_key in seen_rolls:
            raise HTTPException(
                status_code=409,
                detail=f"Row {row_number}: duplicate class_name and roll_no",
            )
        seen_rolls.add(roll_key)
        students.append(student)

    if not students:
        raise HTTPException(status_code=422, detail="CSV contains no student rows")

    try:
        await database.insert_many(
            "students", [student.model_dump() for student in students]
        )
    except DuplicateRecordError as error:
        for student in students:
            await database.delete("students", student.id)
        raise HTTPException(
            status_code=409,
            detail="A student email or class/roll number already exists",
        ) from error
    return students


@router.post(
    "/sessions/import",
    response_model=list[Session],
    status_code=status.HTTP_201_CREATED,
    tags=["Sessions"],
)
async def import_timetable(
    request: Request,
    payload: TimetableUpload,
    account: dict[str, Any] = Depends(require_admin),
) -> list[Session]:
    reader = csv.DictReader(StringIO(payload.csv))
    required_headers = {"subject_id", "starts_at", "ends_at", "camera_id"}
    if reader.fieldnames is None or not required_headers.issubset(reader.fieldnames):
        raise HTTPException(
            status_code=422,
            detail="CSV headers must include subject_id, starts_at, ends_at, camera_id",
        )

    database = request.app.state.database
    rows: list[Session] = []
    seen_periods: set[tuple[str, str, str, str]] = set()
    for row_number, row in enumerate(reader, start=2):
        if row_number > 1001:
            raise HTTPException(status_code=413, detail="A timetable may contain at most 1000 rows")
        camera_id = (row.get("camera_id") or "").strip()
        if not await database.find_one("cameras", {"id": camera_id}):
            raise HTTPException(status_code=422, detail=f"Row {row_number}: unknown camera_id")

        teacher_id = account["id"]
        if account.get("role") == "admin":
            teacher_email = (row.get("teacher_email") or "").strip()
            teachers = await database.find_accounts_by_email(teacher_email)
            teacher = next((item for item in teachers if item.get("role") == "teacher"), None)
            if teacher is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"Row {row_number}: teacher_email must identify an existing teacher",
                )
            teacher_id = teacher["id"]

        try:
            session_data = SessionCreate(
                subject_id=(row.get("subject_id") or "").strip(),
                teacher_id=teacher_id,
                camera_id=camera_id,
                starts_at=datetime_adapter.validate_python(row.get("starts_at")),
                ends_at=datetime_adapter.validate_python(row.get("ends_at")),
            )
        except ValidationError as error:
            raise HTTPException(
                status_code=422,
                detail=f"Row {row_number}: invalid session period or required value",
            ) from error

        period_key = (
            session_data.teacher_id,
            session_data.camera_id or "",
            session_data.starts_at.isoformat(),
            session_data.ends_at.isoformat(),
        )
        if period_key in seen_periods:
            raise HTTPException(status_code=409, detail=f"Row {row_number}: duplicate period")
        seen_periods.add(period_key)
        session = Session(**session_data.model_dump())
        await _ensure_session_available(request, session.model_dump())
        if any(
            row.teacher_id == session.teacher_id
            or row.camera_id == session.camera_id
            for row in rows
            if row.starts_at < session.ends_at and session.starts_at < row.ends_at
        ):
            raise HTTPException(status_code=409, detail=f"Row {row_number}: overlapping period")
        rows.append(session)

    if not rows:
        raise HTTPException(status_code=422, detail="The timetable contains no sessions")

    inserted: list[Session] = []
    try:
        for session in rows:
            await database.insert("sessions", session.model_dump())
            inserted.append(session)
    except Exception:
        for session in inserted:
            await database.delete("sessions", session.id)
        raise
    return inserted


@router.get(
    "/sessions/{session_id}/results",
    response_model=list[AttendanceResult],
    tags=["Attendance"],
)
async def session_results(
    request: Request,
    session_id: str,
    account: dict[str, Any] = Depends(require_attendance_viewer),
) -> list[AttendanceResult]:
    database = request.app.state.database
    session = await database.find_one("sessions", {"id": session_id})
    if session is None or (
        account.get("role") == "teacher" and session.get("teacher_id") != account["id"]
    ):
        raise HTTPException(status_code=404, detail="Session not found")
    if account.get("role") == "hod":
        teacher = await database.find_one("teachers", {"id": session.get("teacher_id")})
        if not teacher or teacher.get("department") != account.get("department"):
            raise HTTPException(status_code=404, detail="Session not found")
    if account.get("role") == "teacher":
        teacher = await database.find_one("teachers", {"id": account["id"]})
        if not teacher or not teacher.get("department"):
            raise HTTPException(
                status_code=403,
                detail="Your account must be assigned a department before attendance can be reviewed",
            )

    records = await database.find_many("attendance", {"session_id": session_id})
    present_by_student = {record["student_id"]: record for record in records}
    evidence_rows = await database.find_many(
        "attendance_evidence", {"session_id": session_id}
    )
    evidence_by_student = {row["student_id"]: row for row in evidence_rows}
    students = await database.find_many("students", {"status": "active"})
    if account.get("role") == "hod":
        students = [
            student for student in students
            if (student.get("department") or student.get("class_name"))
            == account.get("department")
        ]
    elif account.get("role") == "teacher":
        teacher = await database.find_one("teachers", {"id": account["id"]})
        department = (teacher or {}).get("department")
        if department:
            students = [
                student for student in students
                if (student.get("department") or student.get("class_name"))
                == department
            ]
    if account.get("role") != "teacher" and session.get("class_name") is not None:
        students = [
            student
            for student in students
            if student.get("class_name") == session["class_name"]
            and student.get("semester") == session.get("semester")
        ]
    results: list[AttendanceResult] = []
    for student in students:
        present = present_by_student.get(student["id"])
        evidence = evidence_by_student.get(student["id"], {}).get("slots", {})
        scores = [float(score) for score in evidence.values()]
        results.append(
            AttendanceResult(
                student_id=student["id"],
                name=student.get("name", ""),
                roll_no=student.get("roll_no", ""),
                status=(
                    present.get("status", "present")
                    if present
                    else "pending"
                    if session.get("active")
                    else "review"
                ),
                matched_slots=len(scores),
                confidence=(
                    present["confidence"]
                    if present
                    else sum(scores) / len(scores)
                    if scores
                    else 0.0
                ),
            )
        )
    return results
