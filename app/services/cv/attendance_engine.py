import time


ATTENDANCE_SLOT_COUNT = 12


class AttendanceEvidence:
    def __init__(self, required_slots: int = 6, required_per_third: int = 2) -> None:
        self.required_slots = required_slots
        self.required_per_third = required_per_third
        self._votes: dict[str, dict[int, float]] = {}

    def record(self, slot: int, student_id: str, confidence: float) -> None:
        if not 0 <= slot < ATTENDANCE_SLOT_COUNT:
            raise ValueError("slot must be between 0 and 11")
        if not student_id or not 0 <= confidence <= 1:
            raise ValueError("student_id and a confidence from 0 to 1 are required")
        votes = self._votes.setdefault(student_id, {})
        votes[slot] = max(confidence, votes.get(slot, 0.0))

    def is_present(self, student_id: str) -> bool:
        votes = self._votes.get(student_id, {})
        if len(votes) < self.required_slots:
            return False
        return all(
            sum(slot in votes for slot in range(start, start + 4))
            >= self.required_per_third
            for start in (0, 4, 8)
        )

    def confidence_by_slot(self, student_id: str) -> dict[int, float]:
        return dict(self._votes.get(student_id, {}))


class AttendanceDebouncer:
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
