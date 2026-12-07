from datetime import date, datetime, time, timezone
from typing import Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, model_validator


class Entity(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StudentCreate(BaseModel):
    name: str = Field(min_length=1)
    roll_no: str = Field(min_length=1)
    class_name: str = Field(min_length=1)
    department: str | None = None
    father_name: str | None = None
    gender: str | None = None
    age: str | None = None
    year: str | None = None
    semester: str | None = None
    mobile_no: str | None = None
    address: str | None = None
    status: str = "active"
    email: str | None = Field(default=None, min_length=1)
    role: Literal["student"] = "student"


class Student(StudentCreate, Entity):
    pass


class TeacherStudentRoster(BaseModel):
    id: str
    name: str
    roll_no: str
    class_name: str
    semester: str | None = None
    status: str = "active"


class TeacherCreate(BaseModel):
    name: str = Field(min_length=1)
    email: str = Field(min_length=1)
    department: str | None = None
    mobile_no: str | None = None
    subjects: list[str] = Field(default_factory=list)
    role: Literal["teacher"] = "teacher"


class Teacher(TeacherCreate, Entity):
    pass


class AdminCreate(BaseModel):
    name: str = Field(min_length=1)
    email: str = Field(min_length=1)
    role: Literal["admin"] = "admin"


class Admin(AdminCreate, Entity):
    pass


class HodCreate(BaseModel):
    name: str = Field(min_length=1)
    email: str = Field(min_length=1)
    department: str = Field(min_length=1)
    role: Literal["hod"] = "hod"


class Hod(HodCreate, Entity):
    pass


class AcademicCalendarItemCreate(BaseModel):
    name: str = Field(min_length=1)
    kind: Literal["academic_year", "quarter", "exam", "holiday"]
    starts_on: date
    ends_on: date
    starts_at: time | None = None
    ends_at: time | None = None
    department: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> "AcademicCalendarItemCreate":
        if self.ends_on < self.starts_on:
            raise ValueError("End date must be on or after start date")
        if (self.starts_at is None) != (self.ends_at is None):
            raise ValueError("Both event times must be provided together")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("Event end time must be later than its start time")
        if self.kind == "exam" and self.starts_at is None:
            raise ValueError("Exam schedules must include start and end times")
        return self


class AcademicCalendarItem(AcademicCalendarItemCreate, Entity):
    owner_id: str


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
    department: str | None = None
    class_name: str | None = None
    semester: str | None = None

    @model_validator(mode="after")
    def validate_assignment(self) -> "CameraCreate":
        assignment = (self.department, self.class_name, self.semester)
        if any(assignment) and not all(assignment):
            raise ValueError(
                "Department, class, and semester must all be set for a camera assignment"
            )
        return self


class Camera(CameraCreate, Entity):
    pass


class TeacherCameraAssignment(BaseModel):
    id: str
    name: str
    location: str
    department: str
    class_name: str
    semester: str
    status: str


class TeacherCameraAvailability(BaseModel):
    camera_id: str
    online: bool
    message: str


class TeacherSessionStart(BaseModel):
    subject_id: str = Field(min_length=1)
    class_name: str = Field(min_length=1)
    semester: str = Field(min_length=1)
    camera_id: str | None = None
    camera_source: Literal["fixed", "mobile"] = "fixed"

    @model_validator(mode="after")
    def require_camera_for_fixed_source(self) -> "TeacherSessionStart":
        if self.camera_source == "fixed" and not self.camera_id:
            raise ValueError("Select an assigned camera for fixed-camera sessions")
        return self


class SessionCreate(BaseModel):
    subject_id: str | None = None
    teacher_id: str | None = None
    camera_id: str | None = None
    department: str | None = None
    attendance_scope: Literal["class", "department"] = "class"
    roster_student_ids: list[str] | None = None
    class_name: str | None = None
    semester: str | None = None
    camera_source: Literal["fixed", "mobile"] = "fixed"
    starts_at: datetime
    ends_at: datetime
    active: bool = True
    timetable_id: str | None = None
    period_number: int | None = Field(default=None, ge=1, le=6)

    @model_validator(mode="after")
    def validate_period(self) -> "SessionCreate":
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("Session times must include a timezone")
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at")
        if self.active and (not self.subject_id or not self.teacher_id):
            raise ValueError("Active sessions must have a subject and teacher")
        return self


class Session(SessionCreate, Entity):
    ended_at: datetime | None = None


class TimetablePeriod(BaseModel):
    starts_at: time
    ends_at: time

    @model_validator(mode="after")
    def validate_period(self) -> "TimetablePeriod":
        if self.ends_at <= self.starts_at:
            raise ValueError("Period end must be later than its start")
        return self


def _default_timetable_periods() -> list[TimetablePeriod]:
    return [
        TimetablePeriod(starts_at=time(10, 15), ends_at=time(11, 15)),
        TimetablePeriod(starts_at=time(11, 15), ends_at=time(12, 15)),
        TimetablePeriod(starts_at=time(12, 15), ends_at=time(13, 0)),
        TimetablePeriod(starts_at=time(14, 0), ends_at=time(15, 0)),
        TimetablePeriod(starts_at=time(15, 0), ends_at=time(16, 0)),
        TimetablePeriod(starts_at=time(16, 0), ends_at=time(17, 0)),
    ]


class WeeklyTimetableCreate(BaseModel):
    name: str = Field(min_length=1)
    starts_on: date
    ends_on: date | None = None
    timezone: str = "Asia/Kolkata"
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5])
    holidays: list[date] = Field(default_factory=list)
    periods: list[TimetablePeriod] = Field(default_factory=_default_timetable_periods)

    @model_validator(mode="after")
    def validate_timetable(self) -> "WeeklyTimetableCreate":
        if self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("End date must be on or after start date")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as error:
            raise ValueError("Unknown IANA timezone") from error
        if not self.weekdays or any(day not in range(7) for day in self.weekdays):
            raise ValueError("Weekdays must contain values from 0 to 6")
        if len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError("Weekdays must be unique")
        if any(day < self.starts_on or (self.ends_on and day > self.ends_on) for day in self.holidays):
            raise ValueError("Holiday dates must fall within the timetable range")
        if len(self.periods) != 6:
            raise ValueError("A timetable must define exactly six periods")
        if any(
            current.starts_at < previous.ends_at
            for previous, current in zip(self.periods, self.periods[1:])
        ):
            raise ValueError("Timetable periods must not overlap")
        return self


class WeeklyTimetable(WeeklyTimetableCreate, Entity):
    owner_id: str
    owner_role: Literal["admin", "teacher"]


class AttendanceCreate(BaseModel):
    session_id: str
    student_id: str
    status: Literal["present", "absent", "review"] = "present"
    confidence: float = Field(ge=0, le=1)
    camera_id: str | None = None
    source: Literal["manual", "automatic"] = "manual"
    marked_by: str | None = None


class Attendance(AttendanceCreate, Entity):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LogCreate(BaseModel):
    level: str = "info"
    event_type: str
    message: str


class Log(LogCreate, Entity):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
