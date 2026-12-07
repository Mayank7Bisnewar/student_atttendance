import asyncio
import base64
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import cv2
from fastapi.testclient import TestClient
import numpy as np
import pytest
from pydantic import ValidationError

from main import app, automatic_attendance_enabled, ensure_initial_admin
from app.core import firebase_auth
from app.core.config import Settings
from app.core.database import Database
from app.core.enrollment_protection import (
    ENROLLMENT_REQUEST_BODY_LIMITS,
    EnrollmentRequestBodyLimitMiddleware,
)
from app.api.v1.endpoints import resources as resource_endpoints
from app.models.common import (
    AcademicCalendarItem,
    Admin,
    Attendance,
    Camera,
    Hod,
    Session,
    Student,
    Teacher,
    WeeklyTimetable,
)
from app.services.cv.camera_stream import CameraStream
from app.services.cv.attendance_scheduler import AttendanceScheduler
from app.services.cv.attendance_engine import AttendanceDebouncer, AttendanceEvidence
from app.services.cv.recognizer import (
    ENROLLMENT_POSES,
    EnrollmentImageAnalysis,
    FaceRecognizer,
    _enrollment_image_dimensions,
)
from app.services.timetable_expander import expand_timetables


def test_frontend_origins_allow_localhost_loopback_aliases(monkeypatch) -> None:
    monkeypatch.setenv("FRONTEND_ORIGINS", "http://localhost:4200")
    settings = Settings()
    assert settings.frontend_origins == [
        "http://localhost:4200",
        "http://127.0.0.1:4200",
    ]


def test_local_camera_requests_high_resolution_capture(monkeypatch) -> None:
    class Capture:
        def __init__(self) -> None:
            self.settings: list[tuple[int, int]] = []

        def set(self, prop: int, value: int) -> None:
            self.settings.append((prop, value))

    capture = Capture()
    cv2_stub = SimpleNamespace(
        CAP_PROP_FRAME_WIDTH=3,
        CAP_PROP_FRAME_HEIGHT=4,
        VideoCapture=lambda source: capture,
    )
    monkeypatch.setattr(
        "app.services.cv.camera_stream.importlib.import_module",
        lambda name: cv2_stub,
    )

    CameraStream("0").start()

    assert capture.settings == [(3, 3840), (4, 2160)]


def _photo_data(pose: str, suffix: str = "") -> str:
    import base64

    return "data:image/jpeg;base64," + base64.b64encode(
        f"{pose}:{suffix}".encode()
    ).decode("ascii")


def _complete_enrollment_challenge(client, headers) -> tuple[str, list[dict[str, str]]]:
    challenge_response = client.post(
        "/api/v1/students/me/enrollment/challenge", headers=headers
    )
    assert challenge_response.status_code == 200
    challenge = challenge_response.json()
    photos = []
    for step_index, pose in enumerate(challenge["poses"]):
        photo = _photo_data(pose)
        step_response = client.post(
            "/api/v1/students/me/enrollment/challenge/step",
            json={
                "challenge_id": challenge["challenge_id"],
                "step_index": step_index,
                "photo": photo,
            },
            headers=headers,
        )
        assert step_response.status_code == 200
        assert step_response.json()["valid"] is True
        photos.append({"pose": pose, "photo": photo})
    return challenge["challenge_id"], photos


class EnrollmentStubRecognizer:
    model_version = "test-model"
    threshold = 0.8

    def __init__(self) -> None:
        self.analysis_calls = 0
        self.photo_validation_calls = 0

    def analyze_enrollment_image(self, image_bytes: bytes) -> EnrollmentImageAnalysis:
        self.analysis_calls += 1
        return EnrollmentImageAnalysis(
            embedding=[1.0, 0.0],
            confidence=0.99,
            normalized_image=b"normalized-jpeg",
        )

    def validate_enrollment_photo(self, image_bytes: bytes) -> None:
        self.photo_validation_calls += 1
        if image_bytes.endswith(b":no-face"):
            raise ValueError("Each enrollment photo must contain exactly one face")


def test_invalid_sface_model_returns_cors_503_for_enrollment_step(
    monkeypatch, tmp_path
) -> None:
    claims = {"email": "student@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth, "verify_firebase_token", lambda token: claims
    )
    detector_model = tmp_path / "yunet.onnx"
    recognizer_model = tmp_path / "sface.onnx"
    detector_model.touch()
    recognizer_model.touch()
    monkeypatch.setattr(cv2, "FaceDetectorYN_create", lambda *args: object())

    def reject_sface_model(*args):
        raise cv2.error("Failed to parse ONNX model")

    monkeypatch.setattr(cv2, "FaceRecognizerSF_create", reject_sface_model)
    with TestClient(app) as client:
        student = Student(
            name="Asha Reddy",
            roll_no="1",
            class_name="CSE",
            email="student@example.com",
        )
        client.app.state.database.collection("students").documents[student.id] = (
            student.model_dump()
        )
        client.app.state.face_recognizer = FaceRecognizer(
            detector_model_path=str(detector_model),
            recognizer_model_path=str(recognizer_model),
        )
        headers = {
            "Authorization": "Bearer firebase-test-token",
            "Origin": "http://localhost:4200",
        }
        challenge = client.post(
            "/api/v1/students/me/enrollment/challenge", headers=headers
        ).json()
        _, encoded_photo = cv2.imencode(
            ".jpg", np.zeros((100, 100, 3), dtype=np.uint8)
        )
        photo = "data:image/jpeg;base64," + base64.b64encode(
            encoded_photo.tobytes()
        ).decode("ascii")
        response = client.post(
            "/api/v1/students/me/enrollment/challenge/step",
            json={
                "challenge_id": challenge["challenge_id"],
                "step_index": 0,
                "photo": photo,
            },
            headers=headers,
        )

        assert response.status_code == 503
        assert response.headers["access-control-allow-origin"] == (
            "http://localhost:4200"
        )
        assert "SFace recognizer model" in response.json()["detail"]


def test_health_and_admin_student_crud(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "admin@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        admin = Admin(name="Admin", email="admin@example.com")
        client.app.state.database.collection("admins").documents[admin.id] = (
            admin.model_dump()
        )
        headers = {"Authorization": "Bearer firebase-test-token"}
        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["automatic_attendance"] == "disabled"
        response = client.post(
            "/api/v1/students",
            json={
                "name": "Asha",
                "roll_no": "1",
                "class_name": "CSE",
                "email": "asha@example.com",
                "father_name": "Parent Name",
                "mobile_no": "1234567890",
            },
            headers=headers,
        )
        assert response.status_code == 201
        assert "face_embeddings" not in response.json()
        assert "face_photo_paths" not in response.json()
        student_id = response.json()["id"]
        update = client.put(
            f"/api/v1/students/{student_id}",
            json={
                "name": "Asha Updated",
                "roll_no": "1",
                "class_name": "CSE",
                "email": "asha@example.com",
            },
            headers=headers,
        )
        assert update.status_code == 200
        assert "face_embeddings" not in update.json()
        assert "face_photo_paths" not in update.json()
        assert (
            client.get(f"/api/v1/students/{student_id}", headers=headers).json()["name"]
            == "Asha Updated"
        )
        admin_student = client.get(
            f"/api/v1/students/{student_id}", headers=headers
        ).json()
        assert admin_student["father_name"] == "Parent Name"
        assert admin_student["mobile_no"] == "1234567890"
        admin_roster = client.get("/api/v1/students", headers=headers).json()
        assert admin_roster[0]["father_name"] == "Parent Name"
        assert admin_roster[0]["mobile_no"] == "1234567890"
        assert (
            client.delete(f"/api/v1/students/{student_id}", headers=headers).status_code
            == 204
        )
        duplicate = client.post(
            "/api/v1/teachers",
            json={
                "name": "Dr X",
                "email": "admin@example.com",
                "department": "CSE",
            },
            headers=headers,
        )
        assert duplicate.status_code == 409


def test_admin_student_csv_import_validates_all_rows_before_inserting(monkeypatch) -> None:
    claims = {"email": "admin@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: claims,
    )
    headers = {"Authorization": "Bearer firebase-test-token"}
    csv_header = "name,roll_no,department,email,semester\n"
    with TestClient(app) as client:
        admin = Admin(name="Admin", email="admin@example.com")
        client.app.state.database.collection("admins").documents[admin.id] = (
            admin.model_dump()
        )
        invalid_batch = csv_header + (
            "Asha,1,CSE,asha@example.com,2\n"
            "Ravi,2,CSE,,2\n"
        )
        invalid_response = client.post(
            "/api/v1/students/import",
            json={"csv": invalid_batch},
            headers=headers,
        )
        assert invalid_response.status_code == 422
        assert client.get("/api/v1/students", headers=headers).json() == []

        valid_response = client.post(
            "/api/v1/students/import",
            json={
                "csv": csv_header
                + "Asha,1,CSE,asha@example.com,2\n"
                + "Ravi,2,CSE,ravi@example.com,4\n"
            },
            headers=headers,
        )
        assert valid_response.status_code == 201
        assert [student["email"] for student in valid_response.json()] == [
            "asha@example.com",
            "ravi@example.com",
        ]
        assert [student["semester"] for student in valid_response.json()] == [
            "2",
            "4",
        ]
        assert [student["class_name"] for student in valid_response.json()] == [
            "CSE",
            "CSE",
        ]
        claims["email"] = "asha@example.com"
        student_session = client.get("/api/v1/auth/session", headers=headers)
        assert student_session.status_code == 200
        assert student_session.json()["role"] == "student"
        assert student_session.json()["email"] == "asha@example.com"


def test_firebase_auth_student_registration_and_admin_access(monkeypatch) -> None:
    claims = {"email": "student@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth, "verify_firebase_token", lambda token: claims
    )
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/v1/students",
                json={
                    "name": "Asha",
                    "roll_no": "1",
                    "class_name": "CSE",
                    "email": "student@example.com",
                },
            ).status_code
            == 401
        )
        headers = {"Authorization": "Bearer firebase-test-token"}
        claims["email_verified"] = False
        assert client.get("/api/v1/auth/session", headers=headers).status_code == 401
        claims["email_verified"] = True
        response = client.get("/api/v1/auth/session", headers=headers)
        assert response.status_code == 404
        student = Student(
            name="Asha",
            roll_no="1",
            class_name="CSE",
            department="CSE",
            email="student@example.com",
        )
        client.app.state.database.collection("students").documents[student.id] = (
            student.model_dump()
        )

        registration = client.post(
            "/api/v1/auth/register/student",
            json={
                "name": "Asha",
                "roll_no": "1",
                "class_name": "CSE",
                "role": "admin",
            },
            headers=headers,
        )
        assert registration.status_code == 201
        assert registration.json()["role"] == "student"
        assert registration.json()["id"] == student.id
        assert client.get("/api/v1/auth/session", headers=headers).json()["role"] == (
            "student"
        )
        assert (
            client.post(
                "/api/v1/auth/register/student",
                json={"name": "Asha", "roll_no": "1", "class_name": "CSE"},
                headers=headers,
            ).status_code
            == 201
        )
        assert (
            client.get("/api/v1/students", headers=headers).status_code == 403
        )


def test_student_registration_requires_preapproved_email(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "student@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/register/student",
            json={"name": "Asha", "roll_no": "1", "class_name": "CSE"},
            headers={"Authorization": "Bearer registration-test-token"},
        )
        assert response.status_code == 403
        assert "not been approved" in response.json()["detail"]


def test_teacher_can_read_but_not_manage_student_roster_or_staff(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "teacher@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        teacher = Teacher(
            name="Dr X", email="teacher@example.com", department="CSE", subjects=[]
        )
        client.app.state.database.collection("teachers").documents[teacher.id] = (
            teacher.model_dump()
        )
        student = Student(
            name="Asha",
            roll_no="1",
            class_name="CSE",
            department="CSE",
            semester="2",
            father_name="Parent Name",
            gender="F",
            age="18",
            mobile_no="1234567890",
            address="Private Address",
        )
        client.app.state.database.collection("students").documents[student.id] = (
            student.model_dump()
        )
        headers = {"Authorization": "Bearer firebase-test-token"}
        response = client.post(
            "/api/v1/students",
            json={
                "name": "Asha",
                "roll_no": "1",
                "class_name": "CSE",
                "email": "asha@example.com",
            },
            headers=headers,
        )
        assert response.status_code == 403
        roster = client.get("/api/v1/students", headers=headers)
        assert roster.status_code == 200
        expected_roster = {
            "id": student.id,
            "name": "Asha",
            "roll_no": "1",
            "class_name": "CSE",
            "semester": "2",
            "status": "active",
        }
        assert roster.json() == [expected_roster]
        assert client.get(
            f"/api/v1/students/{student.id}", headers=headers
        ).json() == expected_roster
        assert (
            client.post(
                "/api/v1/teachers",
                json={"name": "Dr X", "email": "x@example.com"},
                headers=headers,
            ).status_code
            == 403
        )


def test_hod_is_limited_to_assigned_department_and_can_manage_calendar(monkeypatch) -> None:
    claims = {"email": "hod@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth, "verify_firebase_token", lambda token: claims
    )
    with TestClient(app) as client:
        database = client.app.state.database
        hod = Hod(name="HOD", email="hod@example.com", department="CSE")
        database.collection("hods").documents[hod.id] = hod.model_dump()
        other_student = Student(
            name="Ravi",
            roll_no="2",
            class_name="ECE",
            department="ECE",
            email="ravi@example.com",
        )
        database.collection("students").documents[other_student.id] = (
            other_student.model_dump()
        )
        headers = {"Authorization": "Bearer hod-token"}
        account = client.get("/api/v1/auth/session", headers=headers).json()
        assert account["role"] == "hod"
        assert account["department"] == "CSE"

        created_student = client.post(
            "/api/v1/students",
            json={
                "name": "Asha",
                "roll_no": "1",
                "class_name": "CSE",
                "department": "CSE",
                "email": "asha@example.com",
            },
            headers=headers,
        )
        assert created_student.status_code == 201
        imported_student = client.post(
            "/api/v1/students/import",
            json={
                "csv": (
                    "name,roll_no,class_name,department,email\n"
                    "Meera,4,CSE,,meera@example.com\n"
                )
            },
            headers=headers,
        )
        assert imported_student.status_code == 201
        assert imported_student.json()[0]["department"] == "CSE"
        assert client.post(
            "/api/v1/students/import",
            json={
                "csv": (
                    "name,roll_no,class_name,department,email\n"
                    "Ravi,5,ECE,ECE,ravi-import@example.com\n"
                )
            },
            headers=headers,
        ).status_code == 403
        assert {
            row["email"]
            for row in client.get("/api/v1/students", headers=headers).json()
        } == {"asha@example.com", "meera@example.com"}
        assert client.post(
            "/api/v1/students",
            json={
                "name": "Ravi",
                "roll_no": "3",
                "class_name": "ECE",
                "department": "ECE",
                "email": "ravi2@example.com",
            },
            headers=headers,
        ).status_code == 403
        assert client.post(
            "/api/v1/teachers",
            json={
                "name": "Dr C",
                "email": "teacher@example.com",
                "department": "CSE",
            },
            headers=headers,
        ).status_code == 201
        assert client.post(
            "/api/v1/hods",
            json={
                "name": "Other HOD",
                "email": "other-hod@example.com",
                "department": "ECE",
            },
            headers=headers,
        ).status_code == 403
        assert client.post(
            "/api/v1/academic-calendar",
            json={
                "name": "CSE Quarter 1",
                "kind": "quarter",
                "starts_on": "2026-07-01",
                "ends_on": "2026-09-30",
            },
            headers=headers,
        ).status_code == 201
        assert client.post(
            "/api/v1/academic-calendar",
            json={
                "name": "ECE Quarter 1",
                "kind": "quarter",
                "starts_on": "2026-07-01",
                "ends_on": "2026-09-30",
                "department": "ECE",
            },
            headers=headers,
        ).status_code == 403
        assert client.post(
            "/api/v1/academic-calendar",
            json={
                "name": "Midterm",
                "kind": "exam",
                "starts_on": "2026-10-10",
                "ends_on": "2026-10-10",
            },
            headers=headers,
        ).status_code == 422
        assert client.post(
            "/api/v1/academic-calendar",
            json={
                "name": "Midterm",
                "kind": "exam",
                "starts_on": "2026-10-10",
                "ends_on": "2026-10-10",
                "starts_at": "09:00",
                "ends_at": "12:00",
            },
            headers=headers,
        ).status_code == 201


def test_hod_can_manage_only_department_camera_assignments(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "hod@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        hod = Hod(name="HOD", email="hod@example.com", department="CSE")
        client.app.state.database.collection("hods").documents[hod.id] = (
            hod.model_dump()
        )
        headers = {"Authorization": "Bearer firebase-test-token"}

        created = client.post(
            "/api/v1/cameras",
            json={
                "name": "Room 1",
                "location": "Building A",
                "source": "rtsp://camera.local/stream",
                "department": "CSE",
                "class_name": "CSE-A",
                "semester": "4",
            },
            headers=headers,
        )
        assert created.status_code == 201
        assert len(client.get("/api/v1/cameras", headers=headers).json()) == 1
        assert client.post(
            "/api/v1/cameras",
            json={
                "name": "Other department",
                "location": "Building B",
                "source": "0",
                "department": "ECE",
                "class_name": "ECE-A",
                "semester": "4",
            },
            headers=headers,
        ).status_code == 403


def test_teacher_session_shows_department_roster_and_camera_is_class_assigned(monkeypatch) -> None:
    claims = {"email": "teacher@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: claims,
    )
    monkeypatch.setattr(resource_endpoints, "_camera_has_frame", lambda source: True)
    with TestClient(app) as client:
        database = client.app.state.database
        teacher = Teacher(
            name="Dr X",
            email="teacher@example.com",
            department="CSE",
            subjects=["CC"],
        )
        students = [
            Student(
                name="Asha",
                roll_no="1",
                class_name="CSE-A",
                department="CSE",
                semester="4",
                email="asha@example.com",
            ),
            Student(
                name="Ravi",
                roll_no="2",
                class_name="CSE-B",
                department="CSE",
                semester="4",
                email="ravi@example.com",
            ),
            Student(
                name="Mina",
                roll_no="3",
                class_name="CSE-A",
                department="CSE",
                semester="3",
                email="mina@example.com",
            ),
        ]
        camera = Camera(
            name="Room 1",
            location="Building A",
            source="private-camera-source",
            department="CSE",
            class_name="CSE-A",
            semester="4",
        )
        database.collection("teachers").documents[teacher.id] = teacher.model_dump()
        for student in students:
            database.collection("students").documents[student.id] = (
                student.model_dump()
            )
        database.collection("cameras").documents[camera.id] = camera.model_dump()
        headers = {"Authorization": "Bearer firebase-test-token"}

        listed = client.get(
            "/api/v1/teacher/cameras",
            params={"class_name": "CSE-A", "semester": "4"},
            headers=headers,
        )
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [camera.id]
        assert "source" not in listed.json()[0]
        assert client.get(
            f"/api/v1/teacher/cameras/{camera.id}/status",
            params={"class_name": "CSE-A", "semester": "4"},
            headers=headers,
        ).json()["online"]
        monkeypatch.setattr(resource_endpoints, "_camera_has_frame", lambda source: False)
        offline = client.get(
            f"/api/v1/teacher/cameras/{camera.id}/status",
            params={"class_name": "CSE-A", "semester": "4"},
            headers=headers,
        )
        assert offline.status_code == 200
        assert offline.json()["online"] is False
        unavailable = client.post(
            "/api/v1/teacher/sessions",
            json={
                "subject_id": "CC",
                "class_name": "CSE-A",
                "semester": "4",
                "camera_id": camera.id,
                "camera_source": "fixed",
                "duration_minutes": 30,
            },
            headers=headers,
        )
        assert unavailable.status_code == 503
        monkeypatch.setattr(resource_endpoints, "_camera_has_frame", lambda source: True)

        fixed_without_camera = client.post(
            "/api/v1/teacher/sessions",
            json={
                "subject_id": "CC",
                "class_name": "CSE-A",
                "semester": "4",
                "camera_id": None,
                "camera_source": "fixed",
                "duration_minutes": 30,
            },
            headers=headers,
        )
        assert fixed_without_camera.status_code == 422

        started = client.post(
            "/api/v1/teacher/sessions",
            json={
                "subject_id": "CC",
                "class_name": "CSE-A",
                "semester": "4",
                "camera_id": camera.id,
                "camera_source": "fixed",
                "duration_minutes": 30,
            },
            headers=headers,
        )
        assert started.status_code == 201
        session_id = started.json()["id"]
        results = client.get(
            f"/api/v1/sessions/{session_id}/results", headers=headers
        ).json()
        assert {item["student_id"] for item in results} == {
            student.id for student in students
        }
        assert client.post(
            f"/api/v1/sessions/{session_id}/students/{students[1].id}/manual-attendance",
            headers=headers,
        ).status_code == 201
        assert client.post(
            f"/api/v1/sessions/{session_id}/students/{students[2].id}/manual-attendance",
            headers=headers,
        ).status_code == 201
        assert client.post(
            f"/api/v1/sessions/{session_id}/students/{students[0].id}/manual-attendance",
            headers=headers,
        ).status_code == 201

        stopped = client.post(
            f"/api/v1/teacher/sessions/{session_id}/stop", headers=headers
        )
        assert stopped.status_code == 200
        assert stopped.json()["active"] is False
        assert client.post(
            f"/api/v1/teacher/sessions/{session_id}/stop", headers=headers
        ).status_code == 409

        database.collection("cameras").documents.pop(camera.id)
        mobile = client.post(
            "/api/v1/teacher/sessions",
            json={
                "subject_id": "CC",
                "class_name": "CSE-A",
                "semester": "4",
                "camera_id": None,
                "camera_source": "mobile",
                "duration_minutes": 30,
            },
            headers=headers,
        )
        assert mobile.status_code == 201
        assert mobile.json()["camera_id"] is None
        encoded_ok, jpeg = cv2.imencode(
            ".jpg", np.zeros((64, 64, 3), dtype=np.uint8)
        )
        assert encoded_ok
        frame_response = client.post(
            f"/api/v1/teacher/sessions/{mobile.json()['id']}/frames",
            json={
                "image": "data:image/jpeg;base64,"
                + base64.b64encode(jpeg.tobytes()).decode("ascii")
            },
            headers=headers,
        )
        assert frame_response.status_code == 202
        buffered_frames = client.app.state.attendance_scheduler._mobile_frames[
            mobile.json()["id"]
        ]
        assert len(buffered_frames) == 1
        assert buffered_frames[0].shape == (64, 64, 3)
        encoded_high_res, high_res_jpeg = cv2.imencode(
            ".jpg", np.zeros((2800, 2800, 3), dtype=np.uint8)
        )
        assert encoded_high_res
        high_res_response = client.post(
            f"/api/v1/teacher/sessions/{mobile.json()['id']}/frames",
            json={
                "image": "data:image/jpeg;base64,"
                + base64.b64encode(high_res_jpeg.tobytes()).decode("ascii")
            },
            headers=headers,
        )
        assert high_res_response.status_code == 202
        buffered_frames = client.app.state.attendance_scheduler._mobile_frames[
            mobile.json()["id"]
        ]
        assert buffered_frames[-1].shape == (2800, 2800, 3)

        encoded_over_limit, over_limit_jpeg = cv2.imencode(
            ".jpg", np.zeros((2900, 2800, 3), dtype=np.uint8)
        )
        assert encoded_over_limit
        over_limit_response = client.post(
            f"/api/v1/teacher/sessions/{mobile.json()['id']}/frames",
            json={
                "image": "data:image/jpeg;base64,"
                + base64.b64encode(over_limit_jpeg.tobytes()).decode("ascii")
            },
            headers=headers,
        )
        assert over_limit_response.status_code == 422
        assert client.post(
            f"/api/v1/teacher/sessions/{mobile.json()['id']}/frames",
            json={"image": "data:image/jpeg;base64,not-valid-base64"},
            headers=headers,
        ).status_code == 422

        other_teacher = Teacher(
            name="Dr Y",
            email="other-teacher@example.com",
            department="CSE",
        )
        database.collection("teachers").documents[other_teacher.id] = (
            other_teacher.model_dump()
        )
        claims["email"] = other_teacher.email
        assert client.post(
            f"/api/v1/teacher/sessions/{mobile.json()['id']}/frames",
            json={
                "image": "data:image/jpeg;base64,"
                + base64.b64encode(jpeg.tobytes()).decode("ascii")
            },
            headers=headers,
        ).status_code == 404


def test_teacher_can_mark_only_assigned_session_attendance_manually(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "teacher@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        database = client.app.state.database
        teacher = Teacher(
            name="Dr X",
            email="teacher@example.com",
            subjects=[],
            department="CSE",
        )
        student = Student(
            name="Asha",
            roll_no="1",
            class_name="CSE",
            department="CSE",
            email="asha@example.com",
        )
        session = Session(
            subject_id="CC",
            teacher_id=teacher.id,
            starts_at=datetime.now(timezone.utc) - timedelta(hours=2),
            ends_at=datetime.now(timezone.utc) - timedelta(hours=1),
            active=False,
        )
        database.collection("teachers").documents[teacher.id] = teacher.model_dump()
        database.collection("students").documents[student.id] = student.model_dump()
        database.collection("sessions").documents[session.id] = session.model_dump()
        absent = Attendance(
            session_id=session.id,
            student_id=student.id,
            status="absent",
            confidence=0,
            source="automatic",
        )
        database.collection("attendance").documents[absent.id] = absent.model_dump()
        headers = {"Authorization": "Bearer firebase-test-token"}

        assert client.post(
            "/api/v1/sessions",
            json={
                "subject_id": "CC",
                "teacher_id": teacher.id,
                "camera_id": "camera-1",
                "starts_at": "2026-11-15T08:00:00Z",
                "ends_at": "2026-11-15T09:00:00Z",
            },
            headers=headers,
        ).status_code == 403
        assert client.post(
            "/api/v1/timetables",
            json={
                "name": "Teacher schedule",
                "starts_on": "2026-11-15",
            },
            headers=headers,
        ).status_code == 403

        response = client.post(
            f"/api/v1/sessions/{session.id}/students/{student.id}/manual-attendance",
            headers=headers,
        )
        assert response.status_code == 201
        assert response.json()["status"] == "present"
        assert response.json()["source"] == "manual"
        assert response.json()["marked_by"] == teacher.id
        assert client.post(
            f"/api/v1/sessions/{session.id}/students/{student.id}/manual-attendance",
            headers=headers,
        ).status_code == 409
        results = client.get(
            f"/api/v1/sessions/{session.id}/results", headers=headers
        ).json()
        assert next(row for row in results if row["student_id"] == student.id)["status"] == "present"


def test_recognition_and_debouncing() -> None:
    assert FaceRecognizer().match([1, 0], {"student-1": [1, 0]}) == ("student-1", 1.0)
    debouncer = AttendanceDebouncer(30)
    assert debouncer.should_record("session", "student", now=0)
    assert not debouncer.should_record("session", "student", now=1)
    assert debouncer.should_record("session", "student", now=31)


def test_logical_roles_share_accounts_without_cross_role_reads() -> None:
    async def run() -> None:
        database = Database(Settings())
        await database.insert(
            "admins",
            {"id": "admin-1", "email": " ADMIN@EXAMPLE.COM", "name": "Admin"},
        )
        await database.insert(
            "students",
            {"id": "student-1", "email": "student@example.com", "name": "Asha"},
        )

        assert database.collection("admins") is database.collection("students")
        assert [row["id"] for row in await database.find_many("admins")] == [
            "admin-1"
        ]
        assert [row["id"] for row in await database.find_many("students")] == [
            "student-1"
        ]
        assert (await database.find_accounts_by_email("admin@example.com"))[0]["role"] == (
            "admin"
        )

    asyncio.run(run())


def test_initial_admin_bootstrap_is_idempotent() -> None:
    async def run() -> None:
        database = Database(Settings())
        settings = Settings(initial_admin_email=" Admin@Example.com ")
        await ensure_initial_admin(database, settings)
        await ensure_initial_admin(database, settings)

        admins = await database.find_many("admins")
        assert len(admins) == 1
        assert admins[0]["email"] == "Admin@Example.com"
        assert admins[0]["role"] == "admin"

    asyncio.run(run())


def test_mongodb_requires_initial_admin_on_empty_database() -> None:
    async def run() -> None:
        database = Database(Settings())
        settings = Settings(database_mode="mongodb", initial_admin_email="")
        try:
            await ensure_initial_admin(database, settings)
        except RuntimeError as error:
            assert "INITIAL_ADMIN_EMAIL" in str(error)
        else:
            raise AssertionError("Missing first-admin email must fail startup")

    asyncio.run(run())


def test_automatic_attendance_requires_both_validations() -> None:
    settings = Settings(
        cv_mode="live",
        face_recognition_validated=True,
        face_liveness_validated=False,
    )
    assert not automatic_attendance_enabled(settings)
    settings.face_liveness_validated = True
    assert automatic_attendance_enabled(settings)
    settings.cv_mode = "mock"
    assert not automatic_attendance_enabled(settings)


def test_lecture_attendance_requires_six_distributed_slots() -> None:
    evidence = AttendanceEvidence()
    for slot in range(6):
        evidence.record(slot, "student-1", 0.9)
    assert not evidence.is_present("student-1")

    for slot in (4, 5, 8, 9):
        evidence.record(slot, "student-1", 0.9)
    assert evidence.is_present("student-1")

    evidence.record(9, "student-1", 0.95)
    assert len(evidence.confidence_by_slot("student-1")) == 8


def test_admin_cannot_enroll_student_face_photos(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "admin@example.com", "email_verified": True},
    )

    with TestClient(app) as client:
        admin = Admin(name="Admin", email="admin@example.com")
        database = client.app.state.database
        database.collection("admins").documents[admin.id] = admin.model_dump()
        headers = {"Authorization": "Bearer firebase-test-token"}
        response = client.post(
            "/api/v1/students/enroll",
            json={
                "name": "Asha",
                "roll_no": "1",
                "class_name": "CSE",
                "email": "asha@example.com",
                "photos": [_photo_data(pose) for pose in ENROLLMENT_POSES],
            },
            headers=headers,
        )

        assert response.status_code == 403
        assert "student" in response.json()["detail"].lower()
        assert all(
            account.get("role") != "student"
            for account in database.collection("students").documents.values()
        )


def test_student_can_enroll_own_photos_only(monkeypatch, tmp_path) -> None:
    claims = {"email": "student@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth, "verify_firebase_token", lambda token: claims
    )

    with TestClient(app) as client:
        database = client.app.state.database
        student = Student(
            name="Asha Reddy",
            roll_no="1",
            class_name="CSE",
            email="student@example.com",
        )
        database.collection("students").documents[student.id] = student.model_dump()
        client.app.state.settings.face_photo_dir = str(tmp_path)
        recognizer = EnrollmentStubRecognizer()
        client.app.state.face_recognizer = recognizer
        headers = {"Authorization": "Bearer firebase-test-token"}

        status_response = client.get(
            "/api/v1/students/me/enrollment", headers=headers
        )
        assert status_response.json() == {"enrolled": False, "photo_count": 0}
        challenge_response = client.post(
            "/api/v1/students/me/enrollment/challenge", headers=headers
        )
        assert challenge_response.status_code == 200
        challenge = challenge_response.json()
        premature = client.post(
            "/api/v1/students/me/enroll",
            json={
                "challenge_id": challenge["challenge_id"],
                "photos": [
                    {"pose": pose, "photo": _photo_data(pose)}
                    for pose in challenge["poses"]
                ],
            },
            headers=headers,
        )
        assert premature.status_code == 409
        first_pose = challenge["poses"][0]
        validation = client.post(
            "/api/v1/students/me/enrollment/challenge/step",
            json={
                "challenge_id": challenge["challenge_id"],
                "step_index": 0,
                "photo": _photo_data(first_pose, "no-face"),
            },
            headers=headers,
        )
        assert validation.status_code == 200
        assert validation.json()["valid"] is False
        prompt_mismatch = client.post(
            "/api/v1/students/me/enrollment/challenge/step",
            json={
                "challenge_id": challenge["challenge_id"],
                "step_index": 0,
                "photo": _photo_data("does-not-match-prompt"),
            },
            headers=headers,
        )
        assert prompt_mismatch.status_code == 200
        assert prompt_mismatch.json()["valid"] is True
        photos = [
            {
                "pose": first_pose,
                "photo": _photo_data("does-not-match-prompt"),
            }
        ]
        assert recognizer.photo_validation_calls == 2
        assert recognizer.analysis_calls == 0
        replay = client.post(
            "/api/v1/students/me/enrollment/challenge/step",
            json={
                "challenge_id": challenge["challenge_id"],
                "step_index": 0,
                "photo": _photo_data("does-not-match-prompt"),
            },
            headers=headers,
        )
        assert replay.status_code == 409
        for step_index, pose in enumerate(challenge["poses"][1:], start=1):
            photo = _photo_data(pose)
            step_response = client.post(
                "/api/v1/students/me/enrollment/challenge/step",
                json={
                    "challenge_id": challenge["challenge_id"],
                    "step_index": step_index,
                    "photo": photo,
                },
                headers=headers,
            )
            assert step_response.status_code == 200
            assert step_response.json()["valid"] is True
            photos.append({"pose": pose, "photo": photo})

        assert not (tmp_path / student.id).exists()
        tampered_photos = [dict(photo) for photo in photos]
        tampered_photos[0]["photo"] = _photo_data(tampered_photos[0]["pose"], "changed")
        tampered = client.post(
            "/api/v1/students/me/enroll",
            json={
                "challenge_id": challenge["challenge_id"],
                "photos": tampered_photos,
            },
            headers=headers,
        )
        assert tampered.status_code == 422
        assert "changed" in tampered.json()["detail"]

        response = client.post(
            "/api/v1/students/me/enroll",
            json={"challenge_id": challenge["challenge_id"], "photos": photos},
            headers=headers,
        )
        assert response.status_code == 201
        assert response.json() == {"enrolled": True, "photo_count": 5}
        assert database.collection("students").documents[student.id]["name"] == (
            "Asha Reddy"
        )
        enrollment = database.collection("face_enrollments").documents[student.id]
        assert enrollment["student_id"] == student.id
        assert len(enrollment["embeddings"]) == 5
        photo_directory_name = enrollment["photo_paths"][0].split("/", maxsplit=1)[0]
        photo_directory = tmp_path / photo_directory_name
        assert photo_directory_name.startswith("asha-reddy_")
        assert enrollment["photo_paths"] == [
            f"{photo_directory_name}/asha-reddy_{index:03}.jpg"
            for index in range(1, 6)
        ]
        assert all(
            (tmp_path / relative_path).is_file()
            for relative_path in enrollment["photo_paths"]
        )
        assert photo_directory.is_dir()
        assert (
            database.collection("face_enrollment_challenges").documents[
                challenge["challenge_id"]
            ]["status"]
            == "consumed"
        )
        assert (
            client.get("/api/v1/students/me/enrollment", headers=headers).json()
            == {"enrolled": True, "photo_count": 5}
        )
        assert (
            client.post(
                "/api/v1/students/me/enroll",
                json={"challenge_id": challenge["challenge_id"], "photos": photos},
                headers=headers,
            ).status_code
            == 409
        )
        teacher = Teacher(
            name="Dr X", email="teacher@example.com", subjects=[]
        )
        database.collection("teachers").documents[teacher.id] = teacher.model_dump()
        claims["email"] = "teacher@example.com"
        assert (
            client.post(
                "/api/v1/students/me/enroll",
                json={"challenge_id": challenge["challenge_id"], "photos": photos},
                headers=headers,
            ).status_code
            == 403
        )
        admin = Admin(name="Admin", email="admin@example.com")
        database.collection("admins").documents[admin.id] = admin.model_dump()
        claims["email"] = "admin@example.com"
        assert client.delete(
            f"/api/v1/students/{student.id}", headers=headers
        ).status_code == 204
        assert not photo_directory.exists()


def test_student_can_view_own_profile(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "student@example.com", "email_verified": True},
    )

    with TestClient(app) as client:
        student = Student(
            name="Asha Reddy",
            roll_no="1",
            class_name="CSE",
            department="Computing",
            semester="3",
            mobile_no="555-0100",
            email="student@example.com",
        )
        database = client.app.state.database
        database.collection("students").documents[student.id] = student.model_dump()

        response = client.get(
            "/api/v1/students/me/profile",
            headers={"Authorization": "Bearer firebase-test-token"},
        )

        assert response.status_code == 200
        assert response.json()["id"] == student.id
        assert response.json()["name"] == "Asha Reddy"
        assert response.json()["department"] == "Computing"
        assert response.json()["semester"] == "3"


def test_enrollment_request_body_limit_is_checked_before_auth(monkeypatch) -> None:
    path = "/api/v1/students/me/enrollment/challenge"
    monkeypatch.setitem(ENROLLMENT_REQUEST_BODY_LIMITS, path, 1)
    with TestClient(app) as client:
        response = client.post(path, content=b"{}")
    assert response.status_code == 413


def test_enrollment_request_body_limit_catches_streamed_bodies(monkeypatch) -> None:
    path = "/api/v1/students/me/enrollment/challenge"
    monkeypatch.setitem(ENROLLMENT_REQUEST_BODY_LIMITS, path, 1)

    async def run_middleware() -> list[dict]:
        messages = [
            {"type": "http.request", "body": b"{", "more_body": True},
            {"type": "http.request", "body": b"}", "more_body": False},
        ]
        sent = []

        async def receive():
            return messages.pop(0)

        async def send(message):
            sent.append(message)

        async def read_request(scope, receive, send):
            while (await receive()).get("more_body", False):
                pass

        middleware = EnrollmentRequestBodyLimitMiddleware(read_request)
        await middleware(
            {
                "type": "http",
                "method": "POST",
                "path": path,
                "headers": [],
            },
            receive,
            send,
        )
        return sent

    responses = asyncio.run(run_middleware())
    assert responses[0]["status"] == 413


def test_enrollment_photo_fields_reject_oversized_strings() -> None:
    photo = "x" * 8_000_001
    with pytest.raises(ValidationError):
        resource_endpoints.StudentEnrollmentPhoto.model_validate(
            {"pose": "left", "photo": photo}
        )
    with pytest.raises(ValidationError):
        resource_endpoints.EnrollmentChallengeStep.model_validate(
            {"challenge_id": "challenge", "step_index": 0, "photo": photo}
        )


def test_enrollment_requests_are_rate_limited_per_student(monkeypatch) -> None:
    claims = {"email": "student@example.com", "email_verified": True}
    monkeypatch.setattr(firebase_auth, "verify_firebase_token", lambda token: claims)
    with TestClient(app) as client:
        student = Student(
            name="Asha",
            roll_no="1",
            class_name="CSE",
            email="student@example.com",
        )
        client.app.state.database.collection("students").documents[student.id] = (
            student.model_dump()
        )
        client.app.state.enrollment_rate_limiter.max_requests = 1
        headers = {"Authorization": "Bearer firebase-test-token"}

        assert client.post(
            "/api/v1/students/me/enrollment/challenge", headers=headers
        ).status_code == 200
        limited = client.post(
            "/api/v1/students/me/enrollment/challenge", headers=headers
        )
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) > 0


def test_face_recognizer_rejects_oversized_images_before_decode() -> None:
    oversized_png_header = (
        b"\x89PNG\r\n\x1a\n"
        + (13).to_bytes(4, "big")
        + b"IHDR"
        + (4097).to_bytes(4, "big")
        + (1).to_bytes(4, "big")
    )
    with pytest.raises(ValueError, match="16 megapixels"):
        FaceRecognizer().validate_enrollment_photo(oversized_png_header)


def test_face_recognizer_reads_camera_jpeg_dimensions() -> None:
    success, encoded = cv2.imencode(".jpg", np.zeros((2, 3, 3), dtype=np.uint8))
    assert success
    assert _enrollment_image_dimensions(encoded.tobytes()) == (3, 2)


def test_duplicate_face_enrollment_is_flagged_and_admin_approval_allows_retry(
    monkeypatch, tmp_path
) -> None:
    claims = {"email": "new-student@example.com", "email_verified": True}
    monkeypatch.setattr(
        firebase_auth, "verify_firebase_token", lambda token: claims
    )

    with TestClient(app) as client:
        database = client.app.state.database
        existing = Student(
            name="Existing",
            roll_no="1",
            class_name="CSE",
            department="CSE",
            email="existing@example.com",
        )
        candidate = Student(
            name="New",
            roll_no="2",
            class_name="CSE",
            department="CSE",
            email="new-student@example.com",
        )
        admin = Admin(name="Admin", email="admin@example.com")
        database.collection("students").documents[existing.id] = existing.model_dump()
        database.collection("students").documents[candidate.id] = candidate.model_dump()
        database.collection("admins").documents[admin.id] = admin.model_dump()
        database.collection("face_enrollments").documents[existing.id] = {
            "id": existing.id,
            "student_id": existing.id,
            "embeddings": [[1.0, 0.0]],
            "photo_paths": [],
        }
        client.app.state.settings.face_photo_dir = str(tmp_path)
        client.app.state.face_recognizer = EnrollmentStubRecognizer()
        headers = {"Authorization": "Bearer biometric-test-token"}
        challenge_id, photos = _complete_enrollment_challenge(client, headers)
        rejected = client.post(
            "/api/v1/students/me/enroll",
            json={"challenge_id": challenge_id, "photos": photos},
            headers=headers,
        )
        assert rejected.status_code == 409
        flags = database.collection("face_enrollment_flags").documents
        assert len(flags) == 1
        flag = next(iter(flags.values()))
        assert flag["student_id"] == candidate.id
        assert flag["matched_student_id"] == existing.id

        claims["email"] = admin.email
        approved = client.post(
            f"/api/v1/face-enrollment-flags/{flag['id']}/review",
            json={"decision": "approve"},
            headers=headers,
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"

        claims["email"] = candidate.email
        challenge_id, photos = _complete_enrollment_challenge(client, headers)
        retried = client.post(
            "/api/v1/students/me/enroll",
            json={"challenge_id": challenge_id, "photos": photos},
            headers=headers,
        )
        assert retried.status_code == 201
        assert retried.json()["enrolled"] is True


def test_student_attendance_is_scoped_to_own_record_and_calendar_dates(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "student@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        database = client.app.state.database
        student = Student(
            name="Asha",
            roll_no="1",
            class_name="CSE",
            department="CSE",
            email="student@example.com",
        )
        teacher = Teacher(
            name="Dr X",
            email="teacher@example.com",
            department="CSE",
        )
        starts_at = datetime(2026, 11, 15, 8, tzinfo=timezone.utc)
        present_session = Session(
            subject_id="CC",
            teacher_id=teacher.id,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=1),
            active=False,
        )
        absent_session = Session(
            subject_id="DL",
            teacher_id=teacher.id,
            starts_at=starts_at + timedelta(days=1),
            ends_at=starts_at + timedelta(days=1, hours=1),
            active=False,
        )
        database.collection("students").documents[student.id] = student.model_dump()
        database.collection("teachers").documents[teacher.id] = teacher.model_dump()
        database.collection("sessions").documents[present_session.id] = (
            present_session.model_dump()
        )
        database.collection("sessions").documents[absent_session.id] = (
            absent_session.model_dump()
        )
        present = Attendance(
            session_id=present_session.id,
            student_id=student.id,
            confidence=0.9,
        )
        database.collection("attendance").documents[present.id] = present.model_dump()
        quarter = AcademicCalendarItem(
            name="Quarter 2",
            kind="quarter",
            starts_on=date(2026, 11, 1),
            ends_on=date(2026, 11, 30),
            department="CSE",
            owner_id="hod-1",
        )
        database.collection("academic_calendar").documents[quarter.id] = (
            quarter.model_dump(mode="json")
        )
        headers = {"Authorization": "Bearer student-token"}

        calendar = client.get("/api/v1/academic-calendar/me", headers=headers)
        assert calendar.status_code == 200
        assert calendar.json()[0]["id"] == quarter.id
        response = client.get(
            "/api/v1/students/me/attendance"
            "?starts_on=2026-11-15&ends_on=2026-11-15",
            headers=headers,
        )
        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["status"] == "present"
        assert response.json()[0]["date"] == "2026-11-15"


def test_scheduled_session_requires_timezone_aware_period(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "admin@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        admin = Admin(name="Admin", email="admin@example.com")
        client.app.state.database.collection("admins").documents[admin.id] = (
            admin.model_dump()
        )
        headers = {"Authorization": "Bearer firebase-test-token"}
        response = client.post(
            "/api/v1/sessions",
            json={
                "subject_id": "CC",
                "teacher_id": admin.id,
                "camera_id": "camera-1",
                "starts_at": "2026-11-09T09:00:00",
                "ends_at": "2026-11-09T10:00:00",
            },
            headers=headers,
        )
        assert response.status_code == 422

        response = client.post(
            "/api/v1/sessions",
            json={
                "subject_id": "CC",
                "teacher_id": admin.id,
                "camera_id": "camera-1",
                "starts_at": "2026-11-09T09:00:00Z",
                "ends_at": "2026-11-09T10:00:00Z",
            },
            headers=headers,
        )
        assert response.status_code == 201


def test_teacher_cannot_schedule_sessions_from_csv(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "teacher@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        teacher = Teacher(
            name="Dr X",
            email="teacher@example.com",
            subjects=[],
            department="CSE",
        )
        camera_id = "camera-1"
        database = client.app.state.database
        database.collection("teachers").documents[teacher.id] = teacher.model_dump()
        database.collection("cameras").documents[camera_id] = {
            "id": camera_id,
            "source": "0",
        }
        response = client.post(
            "/api/v1/sessions/import",
            json={
                "csv": (
                    "subject_id,starts_at,ends_at,camera_id\n"
                    "CC,2026-11-09T09:00:00Z,2026-11-09T10:00:00Z,camera-1\n"
                )
            },
            headers={"Authorization": "Bearer firebase-test-token"},
        )
        assert response.status_code == 403
        assert client.get(
            "/api/v1/sessions",
            headers={"Authorization": "Bearer firebase-test-token"},
        ).json() == []


def test_admin_can_manage_weekly_timetable_from_api(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "admin@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        teacher = Teacher(name="Dr X", email="teacher@example.com", subjects=[])
        admin = Admin(name="Admin", email="admin@example.com")
        client.app.state.database.collection("admins").documents[admin.id] = (
            admin.model_dump()
        )
        client.app.state.database.collection("teachers").documents[teacher.id] = (
            teacher.model_dump()
        )
        headers = {"Authorization": "Bearer test-token"}
        starts_on = date.today() + timedelta(days=365)
        schedule = {
            "name": "School timetable",
            "starts_on": starts_on.isoformat(),
            "ends_on": (starts_on + timedelta(days=180)).isoformat(),
            "timezone": "Asia/Kolkata",
            "weekdays": [0, 1, 2, 3, 4, 5],
            "holidays": [(starts_on + timedelta(days=20)).isoformat()],
            "periods": [
                {"starts_at": "10:15", "ends_at": "11:15"},
                {"starts_at": "11:15", "ends_at": "12:15"},
                {"starts_at": "12:15", "ends_at": "13:00"},
                {"starts_at": "14:00", "ends_at": "15:00"},
                {"starts_at": "15:00", "ends_at": "16:00"},
                {"starts_at": "16:00", "ends_at": "17:00"},
            ],
        }
        created = client.post("/api/v1/timetables", json=schedule, headers=headers)
        assert created.status_code == 201, created.text
        timetable_id = created.json()["id"]

        schedule["periods"][0] = {"starts_at": "10:00", "ends_at": "11:00"}
        updated = client.put(
            f"/api/v1/timetables/{timetable_id}",
            json=schedule,
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["periods"][0]["starts_at"] == "10:00:00"
        assert client.get("/api/v1/timetables", headers=headers).json()[0]["id"] == (
            timetable_id
        )

        assigned_session = {
            "id": f"{timetable_id}:assigned",
            "timetable_id": timetable_id,
            "subject_id": "CC",
            "teacher_id": teacher.id,
            "camera_id": "camera-1",
            "starts_at": datetime.combine(
                starts_on, datetime.min.time(), tzinfo=timezone.utc
            ),
            "ends_at": datetime.combine(
                starts_on, datetime.min.time(), tzinfo=timezone.utc
            )
            + timedelta(hours=1),
            "active": False,
        }
        client.app.state.database.collection("sessions").documents[
            assigned_session["id"]
        ] = assigned_session
        assert (
            client.delete(
                f"/api/v1/timetables/{timetable_id}", headers=headers
            ).status_code
            == 204
        )
        assert (
            assigned_session["id"]
            in client.app.state.database.collection("sessions").documents
        )


def test_timetable_expansion_skips_holidays_and_is_idempotent() -> None:
    async def run() -> None:
        database = Database(Settings())
        timetable = WeeklyTimetable(
            name="School timetable",
            starts_on=date(2026, 1, 5),
            ends_on=date(2026, 1, 17),
            holidays=[date(2026, 1, 6)],
            owner_id="teacher-1",
            owner_role="teacher",
        )
        await database.insert("timetables", timetable.model_dump(mode="json"))

        assert await expand_timetables(database, today=date(2026, 1, 5)) == 66
        sessions = await database.find_many("sessions")
        assert len(sessions) == 66
        assert await expand_timetables(database, today=date(2026, 1, 5)) == 0
        assert all(session["active"] is False for session in sessions)
        assert all(session["teacher_id"] == "teacher-1" for session in sessions)
        assert not any(
            session["starts_at"].astimezone(timezone.utc).date() == date(2026, 1, 6)
            for session in sessions
        )
        first_period = next(
            session
            for session in sessions
            if session["id"] == f"{timetable.id}:2026-01-05:1"
        )
        assert first_period["starts_at"].isoformat() == "2026-01-05T04:45:00+00:00"
        last_period = next(
            session
            for session in sessions
            if session["id"] == f"{timetable.id}:2026-01-17:6"
        )
        assert last_period["ends_at"].isoformat() == "2026-01-17T11:30:00+00:00"

    asyncio.run(run())


def test_timetable_rejects_overlapping_periods() -> None:
    with pytest.raises(ValueError, match="must not overlap"):
        WeeklyTimetable(
            name="Invalid timetable",
            starts_on=date(2026, 1, 5),
            owner_id="teacher-1",
            owner_role="teacher",
            periods=[
                {"starts_at": "10:15", "ends_at": "11:15"},
                {"starts_at": "11:00", "ends_at": "12:00"},
                {"starts_at": "12:15", "ends_at": "13:00"},
                {"starts_at": "14:00", "ends_at": "15:00"},
                {"starts_at": "15:00", "ends_at": "16:00"},
                {"starts_at": "16:00", "ends_at": "17:00"},
            ],
        )


def test_session_results_return_review_state_without_biometrics(monkeypatch) -> None:
    monkeypatch.setattr(
        firebase_auth,
        "verify_firebase_token",
        lambda token: {"email": "teacher@example.com", "email_verified": True},
    )
    with TestClient(app) as client:
        teacher = Teacher(
            name="Dr X",
            email="teacher@example.com",
            subjects=[],
            department="CSE",
        )
        database = client.app.state.database
        database.collection("teachers").documents[teacher.id] = teacher.model_dump()
        database.collection("sessions").documents["session-1"] = {
            "id": "session-1",
            "teacher_id": teacher.id,
            "active": False,
        }
        database.collection("students").documents["student-1"] = {
            "id": "student-1",
            "role": "student",
            "name": "Asha",
            "roll_no": "1",
            "status": "active",
            "class_name": "CSE",
            "department": "CSE",
            "face_embeddings": [[1.0, 0.0]],
            "face_photo_paths": ["private/1.jpg"],
        }
        database.collection("attendance_evidence").documents["session-1:student-1"] = {
            "id": "session-1:student-1",
            "session_id": "session-1",
            "student_id": "student-1",
            "slots": {"0": 0.9},
        }

        response = client.get(
            "/api/v1/sessions/session-1/results",
            headers={"Authorization": "Bearer firebase-test-token"},
        )
        assert response.status_code == 200
        result = response.json()[0]
        assert result["status"] == "review"
        assert result["matched_slots"] == 1
        assert "face_embeddings" not in result
        assert "face_photo_paths" not in result


def test_scheduler_marks_live_matches_and_finalizes_absent_or_review() -> None:
    class StubRecognizer:
        def embed_frame(self, frame: object) -> list[tuple[list[float], float]]:
            return [([1.0, 0.0], 0.99)]

        def match(
            self,
            embedding: list[float],
            candidates: dict[str, list[list[float]]],
        ) -> tuple[str | None, float]:
            return "student-1", 0.9

        def prepare_gallery(self, candidates: dict[str, list[list[float]]]) -> object:
            return candidates

        def match_prepared(
            self, embedding: list[float], gallery: object
        ) -> tuple[str | None, float]:
            return "student-1", 0.9

    async def run() -> None:
        database = Database(Settings())
        starts_at = datetime(2026, 11, 9, 9, tzinfo=timezone.utc)
        ends_at = starts_at + timedelta(hours=8)
        await database.insert(
            "sessions",
            {
                "id": "session-1",
                "active": True,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "camera_id": "camera-1",
                "department": "CSE",
                "attendance_scope": "department",
                "roster_student_ids": ["student-1", "student-2", "student-3"],
            },
        )
        await database.insert("cameras", {"id": "camera-1", "source": "0"})
        for student_id in ("student-1", "student-2", "student-3"):
            await database.insert(
                "students",
                {
                    "id": student_id,
                    "role": "student",
                    "status": "active",
                    "department": "CSE",
                },
            )
        for student_id in ("student-1", "student-2"):
            await database.insert(
                "face_enrollments",
                {
                    "id": student_id,
                    "student_id": student_id,
                    "embeddings": [[1.0, 0.0]] * 5,
                },
            )
        scheduler = AttendanceScheduler(
            database, StubRecognizer(), automatic_attendance_enabled=True
        )
        scheduler._capture_burst = lambda source: [object()]

        await scheduler.tick(starts_at)
        assert await database.find_many("attendance") == []
        await scheduler.tick(starts_at + timedelta(seconds=60))
        present = await database.find_one(
            "attendance", {"session_id": "session-1", "student_id": "student-1"}
        )
        assert present is not None
        assert present["status"] == "present"
        assert present["confidence"] == 0.9

        session = await database.find_one("sessions", {"id": "session-1"})
        await scheduler.finalize_session(
            session, starts_at + timedelta(seconds=120)
        )
        outcomes = {
            row["student_id"]: row["status"]
            for row in await database.find_many("attendance")
        }
        assert outcomes == {
            "student-1": "present",
            "student-2": "absent",
            "student-3": "review",
        }

    asyncio.run(run())


def test_scheduler_does_not_create_official_attendance_by_default() -> None:
    async def run() -> None:
        database = Database(Settings())
        starts_at = datetime(2026, 11, 9, 9, tzinfo=timezone.utc)
        ends_at = starts_at + timedelta(hours=1)
        await database.insert(
            "sessions",
            {
                "id": "session-1",
                "active": True,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "camera_id": "camera-1",
            },
        )
        scheduler = AttendanceScheduler(database, FaceRecognizer())
        await scheduler.tick(ends_at)
        assert await database.find_many("attendance") == []
        assert not (await database.find_one("sessions", {"id": "session-1"}))[
            "active"
        ]

    asyncio.run(run())
