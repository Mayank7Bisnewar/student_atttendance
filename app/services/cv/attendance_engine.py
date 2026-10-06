from collections import defaultdict, deque
from dataclasses import dataclass
import time
from typing import Any


class AttendanceDebouncer:
    """Debounces attendance records to prevent redundant writes within a cooldown window."""

    def __init__(self, cooldown_seconds: float = 30.0) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._last_seen: dict[tuple[str, str], float] = {}

    def should_record(
        self, session_id: str, student_id: str, now: float | None = None
    ) -> bool:
        current = time.monotonic() if now is None else now
        key = (session_id, student_id)
        previous = self._last_seen.get(key)
        if previous is not None and current - previous < self.cooldown_seconds:
            return False
        self._last_seen[key] = current
        return True


@dataclass(frozen=True)
class RecognitionEvent:
    confirmed: bool
    student_id: str | None
    confidence: float
    should_harvest: bool
    status: str  # "present", "cooldown", "voting", "unknown"
    message: str


class AttendanceEngine:
    """Multi-frame consensus and attendance dispatch engine."""

    def __init__(
        self,
        cooldown_seconds: float = 30.0,
        consensus_votes: int = 3,
        window_size: int = 5,
        attendance_threshold: float = 0.70,
        harvest_threshold: float = 0.82,
    ) -> None:
        self.debouncer = AttendanceDebouncer(cooldown_seconds=cooldown_seconds)
        self.consensus_votes = consensus_votes
        self.window_size = window_size
        self.attendance_threshold = attendance_threshold
        self.harvest_threshold = harvest_threshold
        # Sliding history per track / candidate: session_id -> track_id -> deque of student_ids
        self._track_history: dict[str, dict[str, deque[str]]] = defaultdict(
            lambda: defaultdict(lambda: deque(maxlen=self.window_size))
        )

    def process_detection(
        self,
        session_id: str,
        track_id: str,
        student_id: str | None,
        confidence: float,
        now: float | None = None,
    ) -> RecognitionEvent:
        """Evaluates multi-frame consensus, checks cooldown, and triggers attendance/harvesting."""
        if not student_id or confidence < self.attendance_threshold:
            return RecognitionEvent(
                confirmed=False,
                student_id=None,
                confidence=confidence,
                should_harvest=False,
                status="unknown",
                message="Face confidence below attendance threshold",
            )

        # Record vote in multi-frame tracklet window
        history = self._track_history[session_id][track_id]
        history.append(student_id)

        # Count votes for this student in recent window
        votes = sum(1 for vote in history if vote == student_id)
        if votes < self.consensus_votes:
            return RecognitionEvent(
                confirmed=False,
                student_id=student_id,
                confidence=confidence,
                should_harvest=False,
                status="voting",
                message=f"Accumulating multi-frame consensus ({votes}/{self.consensus_votes} votes)",
            )

        # Consensus reached: Check attendance debouncer
        should_record = self.debouncer.should_record(session_id, student_id, now=now)
        should_harvest = confidence >= self.harvest_threshold

        if should_record:
            return RecognitionEvent(
                confirmed=True,
                student_id=student_id,
                confidence=confidence,
                should_harvest=should_harvest,
                status="present",
                message="Attendance confirmed by multi-frame consensus",
            )
        else:
            return RecognitionEvent(
                confirmed=False,
                student_id=student_id,
                confidence=confidence,
                should_harvest=should_harvest,
                status="cooldown",
                message="Student already marked present (cooldown active)",
            )