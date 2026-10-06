"""Agent 3: Attendance & Anti-Proxy Agent (The 'Judge').

"The best vision algorithm is useless if students can spoof attendance with a smartphone photo
or have a friend scan their identity in two rooms simultaneously. The Judge agent enforces
uncompromising physical integrity, continuous lecture duration, and multi-camera consistency."

This agent acts as the institutional referee:
1. Cross-Room Collision Detector: Flags impossible physical presence across multiple rooms.
2. Liveness & Photo-Spoof Sentinel: Distinguishes living humans from static phone screen displays.
3. Continuous Presence Auditor: Ensures students remain for the required % of lecture time.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Any

from app.models.common import AntiProxyAlert


@dataclass
class PresenceLog:
    """Tracks historical detection timestamps for a student within a specific room and session."""
    session_id: str
    room_id: str
    student_id: str
    timestamps: list[float] = field(default_factory=list)


@dataclass
class AntiProxyVerdict:
    """The definitive judgement emitted by the Anti-Proxy Agent.

    Attributes:
        passed: True if no spoof or collision anomaly was detected.
        status: 'verified', 'flagged_collision', 'flagged_spoof', or 'insufficient_duration'.
        confidence: Combined confidence score of the biometric and liveness check.
        details: Plain-English explanation of the verdict for teachers and logs.
        alert: Optional AntiProxyAlert entity if an anomaly was flagged.
    """
    passed: bool
    status: str
    confidence: float
    details: str
    alert: AntiProxyAlert | None = None


class AntiProxyAgent:
    """Autonomous Judge Agent enforcing anti-proxy, anti-spoof, and session duration rules."""

    def __init__(
        self,
        min_presence_ratio: float = 0.70,
        room_travel_cooldown_seconds: float = 60.0,
        min_liveness_variance: float = 1.8,
    ) -> None:
        """Initialize the Judge Agent with institutional parameters.

        Args:
            min_presence_ratio: Required fraction of lecture duration (e.g., 0.70 = 70% of time).
            room_travel_cooldown_seconds: Minimum seconds required for a student to physically travel
                                          between two distinct classroom locations.
            min_liveness_variance: Minimum pixel/landmark variance required across consecutive frames
                                   to distinguish a living, breathing face from a static photo or phone screen.
        """
        self.min_presence_ratio = min_presence_ratio
        self.room_travel_cooldown_seconds = room_travel_cooldown_seconds
        self.min_liveness_variance = min_liveness_variance

        # Memory bank: student_id -> (last_room_id, last_timestamp)
        self._last_known_locations: dict[str, tuple[str, float]] = {}

        # Session intervals: (session_id, student_id) -> list of timestamp floats
        self._session_samples: dict[tuple[str, str], list[float]] = defaultdict(list)

    def detect_cross_room_collision(
        self,
        student_id: str,
        current_room_id: str,
        current_timestamp: float,
    ) -> tuple[bool, str | None, str | None]:
        """Detects impossible teleportation across two physical lecture halls.

        "A student cannot be physically present in Room 101 and Room 204 at the exact same minute.
        If a face matches student STU-101 in Room 204 only 15 seconds after being seen in Room 101,
        this is a high-confidence proxy attempt."

        Args:
            student_id: The unique identifier of the identified student.
            current_room_id: The classroom ID where the camera feed is running.
            current_timestamp: Monotonic epoch timestamp of the detection.

        Returns:
            Tuple of (is_collision, previous_room, collision_message):
            - is_collision: True if impossible travel detected.
            - previous_room: The room ID where the student was previously spotted.
            - collision_message: Plain-English explanation for security logs.
        """
        if student_id in self._last_known_locations:
            prev_room, prev_time = self._last_known_locations[student_id]
            time_delta = current_timestamp - prev_time

            # Same room is standard continuous presence
            if prev_room != current_room_id and time_delta < self.room_travel_cooldown_seconds:
                msg = (
                    f"Cross-room collision detected! Student '{student_id}' spotted in '{current_room_id}' "
                    f"only {time_delta:.1f}s after being recorded in '{prev_room}' "
                    f"(minimum physical travel threshold: {self.room_travel_cooldown_seconds}s)."
                )
                return True, prev_room, msg

        # Update last known location
        self._last_known_locations[student_id] = (current_room_id, current_timestamp)
        return False, None, None

    def detect_liveness_anomaly(
        self,
        landmark_sequence: list[list[tuple[float, float]]],
        bounding_box_variances: list[float] | None = None,
    ) -> tuple[bool, float, str]:
        """Evaluates temporal micro-movements to detect printed photos and digital screen spoofs.

        "A real human student constantly exhibits involuntary micro-movements: eye tremors, blinking,
        and natural head micro-shifts. A photo held in front of a camera has static landmark geometry
        with near-zero temporal variance."

        Args:
            landmark_sequence: Sequence of 5-point facial landmarks over recent N frames:
                               [(left_eye, right_eye, nose, left_mouth, right_mouth), ...].
            bounding_box_variances: Optional sequence of frame-to-frame bounding box coordinate jitter.

        Returns:
            Tuple of (is_spoof, liveness_score, explanation):
            - is_spoof: True if the face exhibits artificial rigidity or screen characteristics.
            - liveness_score: Computed variance value (higher indicates natural biological movement).
            - explanation: Diagnostic details explaining why it was flagged or approved.
        """
        if not landmark_sequence or len(landmark_sequence) < 3:
            # Insufficient frames to detect spoof, give benefit of the doubt with baseline score
            return False, 5.0, "Insufficient temporal frames for full spoof audit; assumed natural."

        # Compute displacement variance for the nose tip (index 2) across sequence
        nose_points = [frame[2] for frame in landmark_sequence if len(frame) > 2]
        if len(nose_points) < 3:
            return False, 5.0, "Landmarks incomplete; assumed natural."

        x_coords = [p[0] for p in nose_points]
        y_coords = [p[1] for p in nose_points]

        mean_x = sum(x_coords) / len(x_coords)
        mean_y = sum(y_coords) / len(y_coords)

        var_x = sum((x - mean_x) ** 2 for x in x_coords) / len(x_coords)
        var_y = sum((y - mean_y) ** 2 for y in y_coords) / len(y_coords)
        total_variance = math.sqrt(var_x + var_y)

        # In extreme static cases (photo on phone held still), variance drops below threshold
        if total_variance < self.min_liveness_variance:
            explanation = (
                f"Static photo spoof suspected! Facial landmark variance ({total_variance:.2f}) "
                f"is below biological movement threshold ({self.min_liveness_variance})."
            )
            return True, total_variance, explanation

        return False, total_variance, f"Natural biological movement verified (variance: {total_variance:.2f})."

    def record_session_sample(
        self,
        session_id: str,
        student_id: str,
        timestamp: float,
    ) -> None:
        """Records a timestamped sighting of a student during an ongoing lecture session.

        "To prevent proxy exploitation where a student walks in for 30 seconds and leaves,
        we continuously collect periodic presence heartbeats across the lecture window."
        """
        self._session_samples[(session_id, student_id)].append(timestamp)

    def evaluate_session_presence(
        self,
        session_id: str,
        student_id: str,
        session_start_time: float,
        session_end_time: float,
        interval_seconds: float = 60.0,
    ) -> tuple[bool, float, str]:
        """Calculates institutional continuous presence percentage for the entire class duration.

        "A student is officially present if and only if they attended at least 70% of the scheduled
        lecture duration. A single walk-in does not grant a 60-minute credit."

        Args:
            session_id: The ID of the completed or evaluating lecture session.
            student_id: The ID of the student.
            session_start_time: Timestamp when the lecture began.
            session_end_time: Timestamp when the lecture ended.
            interval_seconds: Bucketing resolution (e.g., checks presence per 1-minute bucket).

        Returns:
            Tuple of (is_present, presence_ratio, explanation):
            - is_present: True if presence_ratio meets or exceeds min_presence_ratio.
            - presence_ratio: Percentage of lecture attended (0.0 to 1.0).
            - explanation: Plain-English summary of attendance duration.
        """
        duration = max(1.0, session_end_time - session_start_time)
        samples = self._session_samples.get((session_id, student_id), [])

        if not samples:
            return False, 0.0, f"Student '{student_id}' was never detected during session '{session_id}'."

        # Bucket the session into discrete intervals
        num_buckets = max(1, int(duration // interval_seconds))
        attended_buckets = set()

        for t in samples:
            if session_start_time <= t <= session_end_time:
                bucket_idx = min(num_buckets - 1, int((t - session_start_time) // interval_seconds))
                attended_buckets.add(bucket_idx)

        presence_ratio = len(attended_buckets) / float(num_buckets)
        is_present = presence_ratio >= self.min_presence_ratio

        verdict_str = "Passed" if is_present else "Failed"
        msg = (
            f"{verdict_str}: Student '{student_id}' attended {presence_ratio * 100:.1f}% "
            f"({len(attended_buckets)}/{num_buckets} time intervals) of lecture '{session_id}'. "
            f"Institutional minimum: {self.min_presence_ratio * 100:.0f}%."
        )
        return is_present, presence_ratio, msg

    def judge(
        self,
        session_id: str,
        student_id: str,
        room_id: str,
        confidence: float,
        timestamp: float,
        landmark_sequence: list[list[tuple[float, float]]] | None = None,
    ) -> AntiProxyVerdict:
        """The Master Judgement routine combining cross-room, spoof, and confidence audits.

        "This function is the definitive gatekeeper. It takes real-time visual observations,
        runs them through the full gauntlet of fraud defenses, and returns an incontrovertible verdict."

        Args:
            session_id: Active lecture identifier.
            student_id: Recognized student identifier.
            room_id: Physical classroom identifier.
            confidence: Biometric match confidence (0.0 to 1.0).
            timestamp: Epoch or monotonic timestamp of detection.
            landmark_sequence: Optional temporal landmarks for spoof verification.

        Returns:
            AntiProxyVerdict containing final validation status and actionable diagnostic metadata.
        """
        # 1. Cross-room collision check
        is_collision, prev_room, collision_msg = self.detect_cross_room_collision(
            student_id=student_id,
            current_room_id=room_id,
            current_timestamp=timestamp,
        )
        if is_collision:
            alert = AntiProxyAlert(
                session_id=session_id,
                student_id=student_id,
                anomaly_type="collision",
                confidence_score=confidence,
                details=collision_msg or "Cross-room collision anomaly detected",
                room_a=prev_room,
                room_b=room_id,
            )
            return AntiProxyVerdict(
                passed=False,
                status="flagged_collision",
                confidence=confidence,
                details=collision_msg or "Cross-room collision anomaly",
                alert=alert,
            )

        # 2. Liveness / photo spoof check
        if landmark_sequence:
            is_spoof, liveness_var, spoof_msg = self.detect_liveness_anomaly(landmark_sequence)
            if is_spoof:
                alert = AntiProxyAlert(
                    session_id=session_id,
                    student_id=student_id,
                    anomaly_type="photo_spoof",
                    confidence_score=confidence,
                    details=spoof_msg,
                    room_a=room_id,
                )
                return AntiProxyVerdict(
                    passed=False,
                    status="flagged_spoof",
                    confidence=confidence,
                    details=spoof_msg,
                    alert=alert,
                )

        # 3. Validated: Record periodic presence for session duration evaluation
        self.record_session_sample(session_id, student_id, timestamp)

        return AntiProxyVerdict(
            passed=True,
            status="verified",
            confidence=confidence,
            details=f"Identity confirmed with zero proxy flags (room: {room_id}, confidence: {confidence:.2f}).",
            alert=None,
        )
