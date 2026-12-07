import asyncio
from datetime import datetime, timedelta, timezone
import logging
import math
from typing import Any

from app.core.database import DuplicateRecordError
from app.models.common import Attendance
from app.services.cv.camera_stream import CameraStream
from app.services.cv.recognizer import FaceRecognizer

logger = logging.getLogger(__name__)

SAMPLE_INTERVAL_SECONDS = 60
REQUIRED_MATCH_SAMPLES = 2
MIN_CAMERA_COVERAGE = 0.7
MIN_SAMPLES_FOR_ABSENCE = 2


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class AttendanceScheduler:
    # shortcut: one worker per deployment; add a Mongo lease before scaling workers.
    def __init__(
        self,
        database: Any,
        recognizer: FaceRecognizer,
        poll_seconds: float = 10,
        automatic_attendance_enabled: bool = False,
    ) -> None:
        self.database = database
        self.recognizer = recognizer
        self.poll_seconds = poll_seconds
        self.automatic_attendance_enabled = automatic_attendance_enabled
        self._mobile_frames: dict[str, list[Any]] = {}

    def submit_mobile_frame(self, session_id: str, frame: Any) -> None:
        frames = self._mobile_frames.setdefault(session_id, [])
        frames.append(frame)
        del frames[:-3]

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                logger.exception("Attendance scheduler iteration failed")
            await asyncio.sleep(self.poll_seconds)

    async def tick(self, now: datetime | None = None) -> None:
        current = _as_utc(now or datetime.now(timezone.utc))
        sessions = await self.database.find_many("sessions", {"active": True})
        for session in sessions:
            start = _as_utc(session["starts_at"])
            end = _as_utc(session["ends_at"])
            if current < start:
                continue
            if current >= end:
                await self._finalize(session, end)
                continue
            if self.automatic_attendance_enabled and self._sample_is_due(
                session, current
            ):
                await self._sample(session, current)

    @staticmethod
    def _sample_is_due(session: dict[str, Any], current: datetime) -> bool:
        last_sample = session.get("last_sample_at")
        return last_sample is None or (
            current - _as_utc(last_sample)
        ).total_seconds() >= SAMPLE_INTERVAL_SECONDS

    async def _sample(
        self, session: dict[str, Any], sampled_at: datetime
    ) -> None:
        camera = await self.database.find_one(
            "cameras", {"id": session.get("camera_id")}
        )
        if session.get("camera_source", "fixed") == "mobile":
            frames = self._mobile_frames.pop(session["id"], [])
        elif camera is not None:
            frames = await asyncio.to_thread(self._capture_burst, camera["source"])
        else:
            frames = []

        students = await self.database.find_many("students", {"status": "active"})
        students = self._session_students(session, students)
        enrollments = await self.database.find_many("face_enrollments")
        enrollment_by_student = {
            item["student_id"]: item for item in enrollments
        }
        gallery = {
            student["id"]: enrollment_by_student[student["id"]]["embeddings"]
            for student in students
            if enrollment_by_student.get(student["id"], {}).get("embeddings")
        }
        prepared_gallery = self.recognizer.prepare_gallery(gallery)
        votes: dict[str, float] = {}
        seen_in_sample: set[str] = set()
        for frame in frames:
            for embedding, _ in self.recognizer.embed_frame(frame):
                student_id, confidence = self.recognizer.match_prepared(
                    embedding, prepared_gallery
                )
                if student_id and student_id not in seen_in_sample:
                    votes[student_id] = max(votes.get(student_id, 0.0), confidence)
                    seen_in_sample.add(student_id)

        sample_number = int(session.get("sample_count", 0)) + 1
        for student_id, confidence in votes.items():
            evidence_id = f"{session['id']}:{student_id}"
            evidence = await self.database.find_one(
                "attendance_evidence", {"id": evidence_id}
            )
            if evidence is None:
                evidence = {
                    "id": evidence_id,
                    "session_id": session["id"],
                    "student_id": student_id,
                    "slots": {},
                }
            evidence["slots"][str(sample_number)] = confidence
            if await self.database.find_one("attendance_evidence", {"id": evidence_id}):
                await self.database.replace(
                    "attendance_evidence", evidence_id, evidence
                )
            else:
                await self.database.insert("attendance_evidence", evidence)

            if len(evidence["slots"]) >= REQUIRED_MATCH_SAMPLES:
                await self._record_present(
                    session, student_id, evidence["slots"].values(), sampled_at
                )

        await self.database.insert(
            "attendance_slots",
            {
                "id": f"{session['id']}:{sample_number}",
                "session_id": session["id"],
                "slot": sample_number,
                "sampled_at": sampled_at,
                "frame_count": len(frames),
            },
        )
        session["sample_count"] = sample_number
        session["last_sample_at"] = sampled_at
        await self.database.replace("sessions", session["id"], session)

    async def _record_present(
        self,
        session: dict[str, Any],
        student_id: str,
        confidence_values: Any,
        timestamp: datetime,
    ) -> None:
        existing = await self.database.find_one(
            "attendance",
            {"session_id": session["id"], "student_id": student_id},
        )
        if existing:
            return
        confidence = sum(float(value) for value in confidence_values) / len(
            confidence_values
        )
        attendance = Attendance(
            session_id=session["id"],
            student_id=student_id,
            status="present",
            confidence=confidence,
            camera_id=session.get("camera_id"),
            source="automatic",
            timestamp=timestamp,
        )
        try:
            await self.database.insert("attendance", attendance.model_dump())
        except DuplicateRecordError:
            if await self.database.find_one(
                "attendance",
                {"session_id": session["id"], "student_id": student_id},
            ) is None:
                raise

    @staticmethod
    def _capture_burst(source: str) -> list[Any]:
        stream = CameraStream(source).start()
        try:
            frames = []
            iterator = stream.frames()
            for _ in range(3):
                frame = next(iterator, None)
                if frame is None:
                    break
                frames.append(frame)
            return frames
        finally:
            stream.stop()

    async def _finalize(
        self, session: dict[str, Any], ended_at: datetime
    ) -> None:
        if not session.get("active"):
            return
        start = _as_utc(session["starts_at"])
        planned_end = _as_utc(session["ends_at"])
        actual_end = min(_as_utc(ended_at), planned_end)
        duration_seconds = max(0.0, (actual_end - start).total_seconds())
        expected_samples = max(
            1, math.ceil(duration_seconds / SAMPLE_INTERVAL_SECONDS)
        )
        samples = await self.database.find_many(
            "attendance_slots", {"session_id": session["id"]}
        )
        valid_samples = sum(sample.get("frame_count", 0) > 0 for sample in samples)
        coverage = valid_samples / expected_samples
        camera_coverage_ok = (
            valid_samples >= MIN_SAMPLES_FOR_ABSENCE
            and coverage >= MIN_CAMERA_COVERAGE
        )

        evidence_rows = await self.database.find_many(
            "attendance_evidence", {"session_id": session["id"]}
        )
        evidence_by_student = {row["student_id"]: row for row in evidence_rows}
        students = await self.database.find_many("students", {"status": "active"})
        students = self._session_students(session, students)
        enrollment_ids = {
            enrollment["student_id"]
            for enrollment in await self.database.find_many("face_enrollments")
            if enrollment.get("embeddings")
        }
        attendance_rows = await self.database.find_many(
            "attendance", {"session_id": session["id"]}
        )
        attendance_by_student = {
            row["student_id"]: row for row in attendance_rows
        }

        for student in students:
            student_id = student["id"]
            current = attendance_by_student.get(student_id)
            if current and current.get("status") == "present":
                continue
            if not self.automatic_attendance_enabled:
                continue

            evidence = evidence_by_student.get(student_id, {}).get("slots", {})
            match_count = len(evidence)
            if self.automatic_attendance_enabled and match_count >= REQUIRED_MATCH_SAMPLES:
                confidence = sum(float(value) for value in evidence.values()) / match_count
                outcome = "present"
            elif not self.automatic_attendance_enabled or student_id not in enrollment_ids:
                confidence = 0.0
                outcome = "review"
            elif match_count:
                confidence = sum(float(value) for value in evidence.values()) / match_count
                outcome = "review"
            elif camera_coverage_ok:
                confidence = 0.0
                outcome = "absent"
            else:
                confidence = 0.0
                outcome = "review"

            attendance = Attendance(
                session_id=session["id"],
                student_id=student_id,
                status=outcome,
                confidence=confidence,
                camera_id=session.get("camera_id"),
                source="automatic",
                timestamp=actual_end,
            )
            attendance_data = attendance.model_dump(exclude_none=True)
            if current:
                attendance_data["id"] = current["id"]
                attendance_data["created_at"] = current.get(
                    "created_at", attendance_data["created_at"]
                )
                await self.database.replace(
                    "attendance", current["id"], attendance_data
                )
            else:
                try:
                    await self.database.insert("attendance", attendance_data)
                except DuplicateRecordError:
                    if await self.database.find_one(
                        "attendance",
                        {
                            "session_id": session["id"],
                            "student_id": student_id,
                        },
                    ) is None:
                        raise

        session["active"] = False
        session["ends_at"] = actual_end
        session["ended_at"] = actual_end
        session["attendance_coverage"] = coverage
        session["updated_at"] = actual_end
        await self.database.replace("sessions", session["id"], session)
        self._mobile_frames.pop(session["id"], None)

    async def finalize_session(
        self, session: dict[str, Any], ended_at: datetime
    ) -> None:
        await self._finalize(session, ended_at)

    @staticmethod
    def _session_students(
        session: dict[str, Any], students: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        roster_ids = session.get("roster_student_ids")
        if roster_ids is not None:
            return [
                student for student in students if student["id"] in set(roster_ids)
            ]
        if session.get("attendance_scope") == "department":
            return [
                student
                for student in students
                if (
                    session.get("department") is None
                    or (student.get("department") or student.get("class_name"))
                    == session["department"]
                )
            ]
        return [
            student
            for student in students
            if (
                session.get("class_name") is None
                or student.get("class_name") == session["class_name"]
            )
            and (
                session.get("semester") is None
                or student.get("semester") == session["semester"]
            )
            and (
                session.get("department") is None
                or (student.get("department") or student.get("class_name"))
                == session["department"]
            )
        ]
