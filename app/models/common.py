from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Entity(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class FaceAsset(BaseModel):
    slot: str  # "erp", "live_frontal", "live_left", "live_right"
    image_path: str
    quality_score: float = 0.0
    embedding: list[float] = Field(default_factory=list)
    captured_at: datetime = Field(default_factory=utc_now)



class StudentCreate(BaseModel):
    name: str = Field(min_length=1)
    roll_no: str = Field(min_length=1)
    class_name: str = Field(min_length=1)
    department: str | None = None
    father_name: str | None = None
    gender: str | None = None
    age: int | None = None
    branch: str | None = None
    year: int | None = None
    semester: int | None = None
    mobile_no: str | None = None
    email: str | None = None
    address: str | None = None
    face_embeddings: list[list[float]] = Field(default_factory=list)
    assets: list[FaceAsset] = Field(default_factory=list)
    status: str = "active"


class Student(StudentCreate, Entity):
    pass


class TeacherCreate(BaseModel):
    name: str = Field(min_length=1)
    email: str
    password_hash: str = ""
    password: str | None = None
    mobile_no: str | None = None
    department: str | None = None
    role: str = "teacher"
    subjects: list[str] = Field(default_factory=list)


class Teacher(TeacherCreate, Entity):
    pass


class CourseCreate(BaseModel):
    name: str = Field(min_length=1)
    code: str = Field(min_length=1)
    schedule: dict[str, Any] = Field(default_factory=dict)


class Course(CourseCreate, Entity):
    pass


class CameraCreate(BaseModel):
    name: str = Field(min_length=1)
    location: str
    source: str = "0"
    status: str = "offline"


class Camera(CameraCreate, Entity):
    pass


class SessionCreate(BaseModel):
    subject_id: str
    teacher_id: str
    camera_id: str | None = None
    active: bool = True


class Session(SessionCreate, Entity):
    started_at: datetime = Field(default_factory=utc_now)
    ended_at: datetime | None = None


class AttendanceCreate(BaseModel):
    session_id: str
    student_id: str
    status: str = "present"
    confidence: float = Field(ge=0, le=1)
    camera_id: str | None = None


class Attendance(AttendanceCreate, Entity):
    timestamp: datetime = Field(default_factory=utc_now)


class LogCreate(BaseModel):
    level: str = "info"
    event_type: str
    message: str


class Log(LogCreate, Entity):
    timestamp: datetime = Field(default_factory=utc_now)


class AntiProxyAlert(Entity):
    session_id: str
    student_id: str
    anomaly_type: str  # "collision", "photo_spoof", "duration_insufficient"
    confidence_score: float = 0.0
    details: str
    room_a: str | None = None
    room_b: str | None = None


class ERPDispatchRecord(Entity):
    session_id: str
    total_records: int
    present_count: int
    absent_count: int
    status: str = "synced"  # "synced", "pending", "failed"
    erp_endpoint: str
    response_code: int = 200
    dispatched_at: datetime = Field(default_factory=utc_now)


class DisputeAuditPackage(BaseModel):
    session_id: str
    student_id: str
    student_name: str
    roll_no: str
    status: str  # "verified_present", "verified_absent", "proxy_flagged"
    presence_percentage: float
    total_detections: int
    audit_hash: str
    evidence_crops: list[str] = Field(default_factory=list)
    verdict_summary: str
    timestamp: datetime = Field(default_factory=utc_now)