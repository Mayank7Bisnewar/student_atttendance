from fastapi.testclient import TestClient

from main import app
from app.core.security import hash_password
from app.services.cv.attendance_engine import AttendanceDebouncer
from app.services.cv.recognizer import FaceRecognizer


def test_health_and_student_crud() -> None:
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        response = client.post("/api/v1/students", json={"name": "Asha", "roll_no": "1", "class_name": "CSE"})
        assert response.status_code == 201
        student_id = response.json()["id"]
        assert client.get(f"/api/v1/students/{student_id}").json()["name"] == "Asha"
        assert client.delete(f"/api/v1/students/{student_id}").status_code == 204


def test_validation_and_authentication() -> None:
    with TestClient(app) as client:
        assert client.post("/api/v1/students", json={"name": "", "roll_no": "1", "class_name": "CSE"}).status_code == 422

        # Test teacher creation with auto password hashing
        create_res = client.post("/api/v1/teachers", json={"name": "Dr X", "email": "x@example.com", "password": "secret"})
        assert create_res.status_code == 201

        # Test login via token endpoint
        token_res = client.post("/api/v1/auth/token", json={"email": "x@example.com", "password": "secret"})
        assert token_res.status_code == 200 and token_res.json()["token_type"] == "bearer"
        token = token_res.json()["access_token"]

        # Test /me endpoint with Bearer header
        me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res.status_code == 200
        assert me_res.json()["email"] == "x@example.com"
        assert me_res.json()["role"] == "teacher"

        # Test default admin login
        admin_login = client.post("/api/v1/auth/login", json={"email": "admin", "password": "admin123"})
        assert admin_login.status_code == 200
        assert admin_login.json()["user"]["role"] == "admin"


def test_recognition_and_debouncing() -> None:
    assert FaceRecognizer().match([1, 0], {"student-1": [1, 0]}) == ("student-1", 1.0)
    debouncer = AttendanceDebouncer(30)
    assert debouncer.should_record("session", "student", now=0)
    assert not debouncer.should_record("session", "student", now=1)
    assert debouncer.should_record("session", "student", now=31)


def test_gallery_and_websocket_live_feed() -> None:
    with TestClient(app) as client:
        # Create student
        created = client.post(
            "/api/v1/students",
            json={"name": "Kavya", "roll_no": "102", "class_name": "ECE"},
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        # Add asset
        asset_payload = {
            "slot": "live_frontal",
            "image_path": "storage/faces/std_kavya_front.webp",
            "quality_score": 0.88,
            "embedding": [0.1] * 512,
        }
        asset_res = client.post(f"/api/v1/students/{sid}/assets", json=asset_payload)
        assert asset_res.status_code == 201
        assert asset_res.json()["slot"] == "live_frontal"
        assert asset_res.json()["total_assets"] == 1

        # Check gallery endpoint
        gallery = client.get(f"/api/v1/students/{sid}/gallery")
        assert gallery.status_code == 200
        data = gallery.json()
        assert data["student_id"] == sid
        assert data["total_assets"] == 1
        assert data["assets"][0]["slot"] == "live_frontal"

        # Check WebSocket live-feed handshake
        with client.websocket_connect("/ws/live-feed") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "telemetry_connected"
            assert init_msg["status"] == "ready"