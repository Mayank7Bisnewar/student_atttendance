import numpy as np
import pytest

from app.models.common import FaceAsset, Student, StudentCreate
from app.services.cv.fqa import FaceQualityAssessor
from app.services.cv.gallery_manager import GalleryManager


def test_student_model_with_assets() -> None:
    student = Student(
        name="Rahul Sharma",
        roll_no="CS101",
        class_name="CS-A",
        assets=[
            FaceAsset(
                slot="erp",
                image_path="storage/faces/std_1_erp.webp",
                quality_score=0.85,
                embedding=[0.1] * 512,
            )
        ],
    )
    assert len(student.assets) == 1
    assert student.assets[0].slot == "erp"
    assert student.assets[0].quality_score == 0.85


def test_fqa_evaluates_resolution_and_blur() -> None:
    fqa = FaceQualityAssessor(min_sharpness=120.0, min_width=112, min_height=112)

    # 1. Reject small image
    small_crop = np.zeros((50, 50, 3), dtype=np.uint8)
    res_small = fqa.evaluate(small_crop)
    assert not res_small.is_valid
    assert any("too small" in reason for reason in res_small.reasons)

    # 2. Reject flat blurry image
    flat_crop = np.full((120, 120, 3), 128, dtype=np.uint8)
    res_flat = fqa.evaluate(flat_crop)
    assert not res_flat.is_valid
    assert any("blurry" in reason for reason in res_flat.reasons)

    # 3. Accept sharp, high-contrast, well-sized image
    # Generate alternating patterns for high Laplacian variance and good exposure
    sharp_crop = np.full((120, 120, 3), 120, dtype=np.uint8)
    sharp_crop[::2, ::2] = 200
    sharp_crop[1::2, 1::2] = 80
    res_sharp = fqa.evaluate(sharp_crop)
    assert res_sharp.sharpness >= 120.0
    assert 80 <= res_sharp.exposure <= 200
    assert res_sharp.is_valid


def test_fqa_pose_estimation() -> None:
    fqa = FaceQualityAssessor()

    # Frontal landmarks: left_eye=(30, 40), right_eye=(90, 40), nose=(60, 60), left_mouth=(40, 85), right_mouth=(80, 85)
    frontal_landmarks = [(30.0, 40.0), (90.0, 40.0), (60.0, 60.0), (40.0, 85.0), (80.0, 85.0)]
    yaw, pitch, slot = fqa.estimate_pose(frontal_landmarks)
    assert slot == "live_frontal"
    assert abs(yaw) <= 10.0

    # Left turn (student looks left, nose shifts right relative to eyes):
    # left_eye=(30, 40), right_eye=(90, 40), nose=(75, 60)
    left_landmarks = [(30.0, 40.0), (90.0, 40.0), (75.0, 60.0), (45.0, 85.0), (85.0, 85.0)]
    yaw, pitch, slot = fqa.estimate_pose(left_landmarks)
    assert slot == "live_left"
    assert 12.0 <= yaw <= 30.0

    # Right turn (student looks right, nose shifts left relative to eyes):
    # left_eye=(30, 40), right_eye=(90, 40), nose=(45, 60)
    right_landmarks = [(30.0, 40.0), (90.0, 40.0), (45.0, 60.0), (35.0, 85.0), (75.0, 85.0)]
    yaw, pitch, slot = fqa.estimate_pose(right_landmarks)
    assert slot == "live_right"
    assert -30.0 <= yaw <= -12.0


def test_gallery_manager_guardrails(tmp_path: pytest.TempPathFactory) -> None:
    gm = GalleryManager(
        storage_dir=str(tmp_path),
        min_match_threshold=0.82,
        replacement_margin=1.20,
    )

    crop = np.zeros((120, 120, 3), dtype=np.uint8)

    # 1. Rejects if confidence < 0.82
    can_harvest, reason = gm.can_harvest(
        match_confidence=0.75,
        slot="live_frontal",
        new_quality=0.8,
        existing_assets=[],
    )
    assert not can_harvest
    assert "below harvester threshold" in reason

    # 2. Rejects harvesting to immutable 'erp' slot
    can_harvest, reason = gm.can_harvest(
        match_confidence=0.90,
        slot="erp",
        new_quality=0.8,
        existing_assets=[],
    )
    assert not can_harvest
    assert "immutable" in reason

    # 3. Successfully harvests first live_frontal asset
    asset = gm.harvest_asset(
        student_id="std_123",
        slot="live_frontal",
        image_crop=crop,
        embedding=[0.2] * 512,
        quality_score=0.60,
        match_confidence=0.88,
        existing_assets=[],
    )
    assert asset is not None
    assert asset.slot == "live_frontal"
    assert asset.quality_score == 0.60

    existing_assets = [asset]

    # 4. Replacement fails if quality is only 10% better (needs +20%)
    can_replace_low, _ = gm.can_harvest(
        match_confidence=0.90,
        slot="live_frontal",
        new_quality=0.65,  # 0.65 < 0.60 * 1.20 = 0.72
        existing_assets=existing_assets,
    )
    assert not can_replace_low

    # 5. Replacement succeeds if quality is 25% better (>= 0.72)
    can_replace_high, _ = gm.can_harvest(
        match_confidence=0.90,
        slot="live_frontal",
        new_quality=0.75,
        existing_assets=existing_assets,
    )
    assert can_replace_high

    new_asset = gm.harvest_asset(
        student_id="std_123",
        slot="live_frontal",
        image_crop=crop,
        embedding=[0.3] * 512,
        quality_score=0.75,
        match_confidence=0.90,
        existing_assets=existing_assets,
    )
    assert new_asset is not None
    updated_list = gm.update_student_assets(existing_assets, new_asset)
    assert len(updated_list) == 1
    assert updated_list[0].quality_score == 0.75


def test_camera_stream_lifecycle() -> None:
    from unittest.mock import MagicMock
    from app.services.cv.camera_stream import CameraStream

    stream = CameraStream()
    # Mock capture to simulate safe start, frame consumption, and clean stop
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False
    stream._capture = mock_cap
    stream._running = True
    assert list(stream.frames()) == []
    stream.stop()
    assert stream.read_latest() is None
    assert mock_cap.release.called


def test_recognizer_multi_pose_matching() -> None:
    from app.services.cv.recognizer import FaceRecognizer

    recognizer = FaceRecognizer(threshold=0.70)
    query_vector = [1.0, 0.0]

    # Student A has 2 pose embeddings: frontal [0.5, 0.5] and profile [1.0, 0.0]
    # Student B has 1 embedding: [0.0, 1.0]
    candidates = {
        "student_A": [[0.5, 0.5], [1.0, 0.0]],
        "student_B": [[0.0, 1.0]],
    }
    match_id, score = recognizer.match(query_vector, candidates)
    assert match_id == "student_A"
    assert pytest.approx(score, 0.01) == 1.0


def test_attendance_engine_multi_frame_consensus() -> None:
    from app.services.cv.attendance_engine import AttendanceEngine

    engine = AttendanceEngine(
        cooldown_seconds=30.0,
        consensus_votes=3,
        window_size=5,
        attendance_threshold=0.70,
        harvest_threshold=0.82,
    )

    # Frame 1: Vote 1 (not confirmed yet)
    evt1 = engine.process_detection(
        session_id="s1", track_id="t101", student_id="std1", confidence=0.85, now=0.0
    )
    assert not evt1.confirmed
    assert evt1.status == "voting"

    # Frame 2: Vote 2 (not confirmed yet)
    evt2 = engine.process_detection(
        session_id="s1", track_id="t101", student_id="std1", confidence=0.85, now=0.5
    )
    assert not evt2.confirmed
    assert evt2.status == "voting"

    # Frame 3: Vote 3 (Consensus reached! Marked present)
    evt3 = engine.process_detection(
        session_id="s1", track_id="t101", student_id="std1", confidence=0.85, now=1.0
    )
    assert evt3.confirmed
    assert evt3.status == "present"
    assert evt3.should_harvest is True  # 0.85 >= 0.82

    # Frame 4: Next frame within cooldown window (cooldown active)
    evt4 = engine.process_detection(
        session_id="s1", track_id="t101", student_id="std1", confidence=0.85, now=2.0
    )
    assert not evt4.confirmed
    assert evt4.status == "cooldown"


def test_detector_landmark_generation() -> None:
    from app.services.cv.detector import FaceDetector

    detector = FaceDetector()
    landmarks = detector._estimate_landmarks_from_box(100, 100, 100, 100)
    assert len(landmarks) == 5
    left_eye, right_eye, nose, left_mouth, right_mouth = landmarks
    assert left_eye[0] < right_eye[0]
    assert left_eye[1] < nose[1] < left_mouth[1]
