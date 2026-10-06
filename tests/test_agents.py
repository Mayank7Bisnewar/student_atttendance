"""Comprehensive Test Suite for Autonomous AI Agents (Agents 3, 4, and 5) & Orchestrator."""

from fastapi.testclient import TestClient
import pytest

from app.models.common import Student
from app.services.agents.anti_proxy_agent import AntiProxyAgent
from app.services.agents.dispute_copilot_agent import DisputeCopilotAgent
from app.services.agents.erp_dispatcher_agent import ERPDispatcherAgent
from app.services.agents.orchestrator import MultiAgentOrchestrator
from main import app


def test_anti_proxy_cross_room_collision() -> None:
    """Tests that Agent 3 detects impossible teleportation between two rooms."""
    agent = AntiProxyAgent(room_travel_cooldown_seconds=60.0)

    # 1. Student seen in Room 101 at t=0
    is_col, prev, msg = agent.detect_cross_room_collision("stu_1", "Room_101", current_timestamp=0.0)
    assert not is_col

    # 2. Student seen in same room at t=20 -> No collision
    is_col, prev, msg = agent.detect_cross_room_collision("stu_1", "Room_101", current_timestamp=20.0)
    assert not is_col

    # 3. Student seen in Room 204 at t=30 (only 10s later!) -> Collision flagged!
    is_col, prev, msg = agent.detect_cross_room_collision("stu_1", "Room_204", current_timestamp=30.0)
    assert is_col
    assert prev == "Room_101"
    assert "Cross-room collision detected" in (msg or "")

    # 4. Student seen in Room 301 after cooldown (t=120s) -> Valid travel, no collision
    is_col, prev, msg = agent.detect_cross_room_collision("stu_1", "Room_301", current_timestamp=120.0)
    assert not is_col


def test_anti_proxy_liveness_spoof_detection() -> None:
    """Tests that Agent 3 detects static photo/screen spoofing via temporal variance."""
    agent = AntiProxyAgent(min_liveness_variance=1.8)

    # 1. Completely frozen/static landmark points (photo held in front of camera)
    static_frame = [(30.0, 40.0), (90.0, 40.0), (60.0, 60.0), (40.0, 85.0), (80.0, 85.0)]
    static_sequence = [static_frame, static_frame, static_frame, static_frame]

    is_spoof, variance, msg = agent.detect_liveness_anomaly(static_sequence)
    assert is_spoof
    assert variance == 0.0
    assert "Static photo spoof suspected" in msg

    # 2. Natural human micro-movements across frames
    natural_sequence = [
        [(30.0, 40.0), (90.0, 40.0), (60.0, 60.0), (40.0, 85.0), (80.0, 85.0)],
        [(30.5, 40.1), (90.2, 39.8), (62.5, 62.0), (40.2, 85.1), (80.1, 84.9)],
        [(29.8, 39.9), (89.7, 40.2), (58.0, 58.5), (39.8, 84.8), (79.9, 85.2)],
    ]
    is_spoof_natural, var_nat, msg_nat = agent.detect_liveness_anomaly(natural_sequence)
    assert not is_spoof_natural
    assert var_nat >= 1.8
    assert "Natural biological movement" in msg_nat


def test_anti_proxy_session_duration_enforcement() -> None:
    """Tests that Agent 3 enforces 70% continuous presence rule."""
    agent = AntiProxyAgent(min_presence_ratio=0.70)
    session_id = "ses_cs301"
    student_id = "stu_100"

    # 50-minute lecture: t=0 to t=3000 seconds
    # Student only attended for 5 minutes (300 seconds)
    agent.record_session_sample(session_id, student_id, 100.0)
    agent.record_session_sample(session_id, student_id, 200.0)

    is_present, ratio, msg = agent.evaluate_session_presence(
        session_id=session_id,
        student_id=student_id,
        session_start_time=0.0,
        session_end_time=3000.0,
        interval_seconds=60.0,
    )
    assert not is_present
    assert ratio < 0.70
    assert "Failed" in msg

    # Student attended throughout the session (e.g. at every 1-minute mark for 80% of class)
    for t in range(0, 2400, 60):
        agent.record_session_sample(session_id, "stu_diligent", float(t))


    is_present_d, ratio_d, msg_d = agent.evaluate_session_presence(
        session_id=session_id,
        student_id="stu_diligent",
        session_start_time=0.0,
        session_end_time=3000.0,
        interval_seconds=60.0,
    )
    assert is_present_d
    assert ratio_d >= 0.70
    assert "Passed" in msg_d


def test_erp_dispatcher_sync_and_alerts() -> None:
    """Tests Agent 4 ERP synchronization and automated defaulter alerts."""
    dispatcher = ERPDispatcherAgent(min_attendance_threshold=75.0, critical_attendance_threshold=65.0)

    # 1. ERP Sync
    roster = [
        {"student_id": "s1", "status": "present", "confidence": 0.95},
        {"student_id": "s2", "status": "absent", "confidence": 0.0},
    ]
    record = dispatcher.sync_attendance_to_erp(session_id="ses_1", roster=roster, simulate=True)
    assert record.status == "synced"
    assert record.total_records == 2
    assert record.present_count == 1
    assert record.absent_count == 1

    # 2. Defaulter alert: Good attendance (85%)
    alert_good = dispatcher.evaluate_defaulter_risk_and_alert(
        student_id="s1", student_name="Alice", attended_lectures=17, total_lectures=20, contact="alice@test.com"
    )
    assert alert_good is None

    # 3. Defaulter alert: Warning level (70%)
    alert_warn = dispatcher.evaluate_defaulter_risk_and_alert(
        student_id="s2", student_name="Bob", attended_lectures=14, total_lectures=20, contact="bob@test.com"
    )
    assert alert_warn is not None
    assert alert_warn.severity == "warning"
    assert alert_warn.current_percentage == 70.0

    # 4. Defaulter alert: Critical level (55%)
    alert_crit = dispatcher.evaluate_defaulter_risk_and_alert(
        student_id="s3", student_name="Charlie", attended_lectures=11, total_lectures=20, contact="charlie@test.com"
    )
    assert alert_crit is not None
    assert alert_crit.severity == "critical"
    assert alert_crit.current_percentage == 55.0

    # 5. Timetable lifecycle scheduler
    event_start = dispatcher.schedule_camera_by_timetable(
        room_id="LH-1",
        course_code="CS101",
        course_name="Operating Systems",
        start_time_iso="10:00",
        end_time_iso="10:50",
        current_time_iso="10:15",
    )
    assert event_start.action == "START_INGESTION"

    event_stop = dispatcher.schedule_camera_by_timetable(
        room_id="LH-1",
        course_code="CS101",
        course_name="Operating Systems",
        start_time_iso="10:00",
        end_time_iso="10:50",
        current_time_iso="10:52",
    )
    assert event_stop.action == "STOP_INGESTION"


def test_dispute_copilot_assistant() -> None:
    """Tests Agent 5 Natural Language Copilot and cryptographic dispute dossier."""
    copilot = DisputeCopilotAgent()

    # 1. Dispute audit package with positive detections
    detections = [
        {"timestamp": 10.0, "confidence": 0.92, "camera_id": "CAM_1"},
        {"timestamp": 15.0, "confidence": 0.95, "camera_id": "CAM_1"},
        {"timestamp": 20.0, "confidence": 0.91, "camera_id": "CAM_1"},
    ]
    audit_pkg = copilot.generate_dispute_audit_package(
        session_id="ses_100",
        student_id="s_10",
        student_name="Rahul",
        roll_no="CS10",
        detection_records=detections,
        evidence_crops=["storage/faces/s_10.webp"],
    )
    assert audit_pkg.status == "verified_present"
    assert audit_pkg.total_detections == 3
    assert len(audit_pkg.audit_hash) == 64  # Valid SHA-256 hash
    assert "VERIFIED PRESENT" in audit_pkg.verdict_summary

    # 2. Dispute audit package with 0 detections -> verified absent
    absent_pkg = copilot.generate_dispute_audit_package(
        session_id="ses_100",
        student_id="s_20",
        student_name="Sneha",
        roll_no="CS20",
        detection_records=[],
    )
    assert absent_pkg.status == "verified_absent"
    assert "VERIFIED ABSENT" in absent_pkg.verdict_summary

    # 3. Copilot NLP query: Absentees
    roster = [
        {"name": "Rahul", "roll_no": "CS10", "status": "present", "confidence": 0.92},
        {"name": "Sneha", "roll_no": "CS20", "status": "absent", "confidence": 0.0},
    ]
    res_absent = copilot.query_copilot("Who was absent in today's class?", roster)
    assert res_absent.intent == "query_absentees"
    assert "Sneha" in res_absent.answer

    # 4. Copilot NLP query: Specific student
    res_student = copilot.query_copilot("What is the status of CS10?", roster)
    assert res_student.intent == "query_student"
    assert "PRESENT" in res_student.answer


def test_multi_agent_orchestrator() -> None:
    """Tests the unified MultiAgentOrchestrator pipeline."""
    orchestrator = MultiAgentOrchestrator()

    student = Student(name="Karan", roll_no="CS99", class_name="CSE")

    # Ingest 3 consensus votes for Karan
    for i in range(3):
        res = orchestrator.process_face_observation(
            session_id="ses_live",
            room_id="Room_1",
            track_id="trk_1",
            student_id="stu_karan",
            confidence=0.92,
            student_model=student,
            now=float(i),
        )

    # By the 3rd detection, multi-frame consensus confirms presence and anti-proxy passes
    assert res.student_id == "stu_karan"
    assert res.recognition_event.status == "present"
    assert res.anti_proxy_verdict.passed

    # Finalize and sync session
    all_students = [
        {"id": "stu_karan", "name": "Karan", "roll_no": "CS99", "total_classes": 10, "attended": 9},
        {"id": "stu_absent", "name": "Vikram", "roll_no": "CS88", "total_classes": 10, "attended": 4},
    ]
    dispatch_rec, alerts = orchestrator.finalize_and_sync_session("ses_live", all_students)
    assert dispatch_rec.status == "synced"
    assert dispatch_rec.present_count == 1
    assert dispatch_rec.absent_count == 1
    assert any(a.student_id == "stu_absent" for a in alerts)


def test_agent_api_endpoints() -> None:
    """Tests the FastAPI HTTP endpoints for the autonomous agents."""
    with TestClient(app) as client:
        # 1. Anti-proxy verify endpoint
        res_proxy = client.post(
            "/api/v1/agents/anti-proxy/verify",
            json={
                "session_id": "ses_test",
                "student_id": "stu_api_1",
                "room_id": "LH_10",
                "confidence": 0.88,
            },
        )
        assert res_proxy.status_code == 200
        assert res_proxy.json()["passed"] is True
        assert res_proxy.json()["status"] == "verified"

        # 2. ERP sync endpoint
        res_erp = client.post(
            "/api/v1/agents/erp/sync",
            json={
                "session_id": "ses_test",
                "roster": [
                    {"student_id": "stu_api_1", "status": "present", "confidence": 0.88},
                ],
                "simulate": True,
            },
        )
        assert res_erp.status_code == 200
        assert res_erp.json()["status"] == "synced"

        # 3. Defaulter alert endpoint
        res_alert = client.post(
            "/api/v1/agents/alerts/defaulters",
            json={
                "student_id": "stu_api_1",
                "student_name": "API Student",
                "attended_lectures": 10,
                "total_lectures": 20,
                "contact": "parent@api.com",
            },
        )
        assert res_alert.status_code == 200
        assert res_alert.json()["status"] == "alert_dispatched"
        assert res_alert.json()["severity"] == "critical"

        # 4. Copilot query endpoint
        res_copilot = client.post(
            "/api/v1/agents/copilot/query",
            json={
                "prompt": "Who missed the lecture?",
                "session_roster": [
                    {"name": "Ananya", "roll_no": "10", "status": "absent"},
                ],
                "session_name": "Maths",
            },
        )
        assert res_copilot.status_code == 200
        assert res_copilot.json()["intent"] == "query_absentees"
        assert "Ananya" in res_copilot.json()["answer"]

        # 5. Dispute audit endpoint
        res_audit = client.get("/api/v1/agents/disputes/ses_test/stu_api_1/audit?student_name=Aarav&roll_no=CS01")
        assert res_audit.status_code == 200
        data = res_audit.json()
        assert data["student_id"] == "stu_api_1"
        assert data["status"] == "verified_present"
        assert len(data["audit_hash"]) == 64


def test_vision_ingestion_agent() -> None:
    """Tests Agent 1: Vision Ingestion Agent frame processing and tracklet dispatch."""
    import numpy as np
    from app.services.agents.vision_ingestion_agent import VisionIngestionAgent

    agent = VisionIngestionAgent(source="0", camera_id="CAM_TEST", room_id="LH_1")
    frame = np.full((480, 640, 3), 128, dtype=np.uint8)

    # Empty frame / gallery match
    gallery = {"stu_test": [0.1] * 512}
    events = agent.process_frame(frame, gallery=gallery, timestamp=10.0)
    assert isinstance(events, list)
    assert agent._frame_count == 1


def test_biometric_harvester_agent() -> None:
    """Tests Agent 2: Biometric Harvester Agent multi-angle quality curation."""
    import numpy as np
    from app.services.agents.biometric_harvester_agent import BiometricHarvesterAgent

    harvester = BiometricHarvesterAgent(min_match_threshold=0.82)

    # 1. Low confidence rejection (< 0.82)
    dummy_crop = np.full((120, 120, 3), 128, dtype=np.uint8)
    dec_low = harvester.evaluate_and_harvest(
        student_id="stu_test",
        match_confidence=0.75,
        face_crop=dummy_crop,
    )
    assert not dec_low.harvested
    assert "drift guardrail" in dec_low.message

    # 2. Blurry crop rejection
    dec_blur = harvester.evaluate_and_harvest(
        student_id="stu_test",
        match_confidence=0.90,
        face_crop=dummy_crop,
    )
    assert not dec_blur.harvested
    assert "FQA" in dec_blur.message

    # 3. Sharp, high-quality crop auto-harvest
    sharp_crop = np.full((120, 120, 3), 120, dtype=np.uint8)
    sharp_crop[::2, ::2] = 200
    sharp_crop[1::2, 1::2] = 80
    landmarks = [(30.0, 40.0), (90.0, 40.0), (60.0, 60.0), (40.0, 85.0), (80.0, 85.0)]

    dec_sharp = harvester.evaluate_and_harvest(
        student_id="stu_test",
        match_confidence=0.92,
        face_crop=sharp_crop,
        landmarks=landmarks,
    )
    assert dec_sharp.harvested
    assert dec_sharp.slot == "live_frontal"
    assert dec_sharp.asset is not None
    assert dec_sharp.asset.slot == "live_frontal"
