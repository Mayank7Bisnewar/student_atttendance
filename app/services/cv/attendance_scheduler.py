import asyncio
from datetime import datetime, timezone
import logging
from typing import Any

from app.models.common import Attendance
from app.services.cv.attendance_engine import ATTENDANCE_SLOT_COUNT, AttendanceEvidence
from app.services.cv.camera_stream import CameraStream
from app.services.cv.recognizer import FaceRecognizer

logger = logging.getLogger(__name__)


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
        self._sampled: set[tuple[str, int]] = set()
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
                await self._finalize(session, current)
                continue
            if not self.automatic_attendance_enabled:
                continue

            duration = (end - start).total_seconds()
            slot = min(
                ATTENDANCE_SLOT_COUNT - 1,
                int((current - start).total_seconds() / duration * ATTENDANCE_SLOT_COUNT),
            )
            slot_start = start.timestamp() + duration * slot / ATTENDANCE_SLOT_COUNT
            slot_midpoint = slot_start + duration / ATTENDANCE_SLOT_COUNT / 2
            key = (session["id"], slot)
            if current.timestamp() < slot_midpoint or key in self._sampled:
                continue
            if await self.database.find_one(
                "attendance_slots", {"id": f"{session['id']}:{slot}"}
            ):
                self._sampled.add(key)
                continue

            await self._sample(session, slot)
            self._sampled.add(key)

    async def _sample(self, session: dict[str, Any], slot: int) -> None:
        camera = await self.database.find_one(
            "cameras", {"id": session.get("camera_id")}
        )
        frames = []
        if session.get("camera_source", "fixed") == "mobile":
            frames = self._mobile_frames.pop(session["id"], [])
        elif camera is not None:
            frames = await asyncio.to_thread(self._capture_burst, camera["source"])

        students = await self.database.find_many("students", {"status": "active"})
        students = self._session_students(session, students)
        enrollments = await self.database.find_many("face_enrollments")
        enrollment_by_student = {
            item["student_id"]: item for item in enrollments
        }
        gallery = {
            student["id"]: enrollment_by_student.get(student["id"], {}).get(
                "embeddings", []
            )
            for student in students
            if enrollment_by_student.get(student["id"], {}).get("embeddings")
        }
        prepared_gallery = self.recognizer.prepare_gallery(gallery)
        votes: dict[str, float] = {}
        for frame in frames:
            seen_in_frame: set[str] = set()
            for embedding, _ in self.recognizer.embed_frame(frame):
                student_id, confidence = self.recognizer.match_prepared(
                    embedding, prepared_gallery
                )
                if student_id and student_id not in seen_in_frame:
                    votes[student_id] = max(votes.get(student_id, 0.0), confidence)
                    seen_in_frame.add(student_id)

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
            evidence["slots"][str(slot)] = max(
                confidence, evidence["slots"].get(str(slot), 0.0)
            )
            if await self.database.find_one("attendance_evidence", {"id": evidence_id}):
                await self.database.replace("attendance_evidence", evidence_id, evidence)
            else:
                await self.database.insert("attendance_evidence", evidence)

        await self.database.insert(
            "attendance_slots",
            {
                "id": f"{session['id']}:{slot}",
                "session_id": session["id"],
                "slot": slot,
                "sampled_at": datetime.now(timezone.utc),
                "frame_count": len(frames),
            },
        )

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

    async def _finalize(self, session: dict[str, Any], ended_at: datetime) -> None:
        evidence_rows = await self.database.find_many(
            "attendance_evidence", {"session_id": session["id"]}
        )
        evidence_by_student = {row["student_id"]: row for row in evidence_rows}
        students = await self.database.find_many("students", {"status": "active"})
        students = self._session_students(session, students)
        for student in students:
            row = evidence_by_student.get(student["id"])
            if row is None:
                continue
            evidence = AttendanceEvidence()
            for slot_text, confidence in row.get("slots", {}).items():
                evidence.record(int(slot_text), student["id"], float(confidence))
            if not evidence.is_present(student["id"]):
                continue
            if await self.database.find_one(
                "attendance",
                {"session_id": session["id"], "student_id": student["id"]},
            ):
                continue
            slot_scores = evidence.confidence_by_slot(student["id"]).values()
            attendance = Attendance(
                session_id=session["id"],
                student_id=student["id"],
                status="present",
                confidence=sum(slot_scores) / len(slot_scores),
                camera_id=session.get("camera_id"),
                timestamp=ended_at,
            )
            await self.database.insert("attendance", attendance.model_dump())

        session["active"] = False
        session["ended_at"] = ended_at
        session["updated_at"] = ended_at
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