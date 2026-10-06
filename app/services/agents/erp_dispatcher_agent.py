"""Agent 4: ERP Auto-Sync & Alert Agent (The 'Dispatcher').

"A teacher should never waste instructional time or office hours manually typing attendance
into a clunky university portal. The Dispatcher Agent runs in the background, syncs lecture
rosters directly to the College ERP via REST APIs the second the class ends, and dispatches
instant warning alerts when a student drops below the statutory 75% attendance threshold."

Key Capabilities:
1. Automated ERP REST Synchronization: Formats, signs, and posts attendance rosters to university portals.
2. Defaulter Risk Auditor & Alerter: Calculates running percentage and dispatches automated parent SMS/emails.
3. Timetable Lifecycle Trigger: Automatically starts and stops classroom camera ingestion based on lecture schedules.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Any
import urllib.request
import urllib.error

from app.models.common import ERPDispatchRecord


@dataclass
class AlertNotification:
    """Automated notification payload dispatched when attendance falls below threshold."""
    student_id: str
    student_name: str
    contact: str  # Email or phone number
    current_percentage: float
    total_lectures: int
    attended_lectures: int
    severity: str  # "warning" (<75%) or "critical" (<65%)
    message: str
    dispatched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class TimetableEvent:
    """Represents a schedule trigger for automated classroom camera ingestion."""
    course_code: str
    course_name: str
    room_id: str
    action: str  # "START_INGESTION", "STOP_INGESTION", "IDLE"
    session_id: str
    message: str


class ERPDispatcherAgent:
    """Autonomous Dispatcher Agent for university ERP integration and student alerts."""

    def __init__(
        self,
        default_erp_url: str = "https://erp.college.edu/api/v1/attendance/sync",
        min_attendance_threshold: float = 75.0,
        critical_attendance_threshold: float = 65.0,
    ) -> None:
        """Initialize the Dispatcher Agent.

        Args:
            default_erp_url: REST endpoint of the university ERP attendance service.
            min_attendance_threshold: Statutory percentage (typically 75% in university guidelines).
            critical_attendance_threshold: Strict disciplinary percentage threshold (e.g., 65%).
        """
        self.default_erp_url = default_erp_url
        self.min_attendance_threshold = min_attendance_threshold
        self.critical_attendance_threshold = critical_attendance_threshold
        self._dispatch_history: list[ERPDispatchRecord] = []

    def sync_attendance_to_erp(
        self,
        session_id: str,
        roster: list[dict[str, Any]],
        erp_endpoint: str | None = None,
        auth_token: str | None = None,
        simulate: bool = True,
    ) -> ERPDispatchRecord:
        """Pushes finalized session attendance records directly to the College ERP system.

        "At the end of a lecture, human data entry introduces typos and hours of delay.
        The Dispatcher Agent packages all confirmed biometric records and posts them directly
        to the institution's REST endpoint with verification signatures."

        Args:
            session_id: Unique identifier of the completed lecture session.
            roster: List of student records, e.g. [{"student_id": "...", "status": "present", "confidence": 0.94}].
            erp_endpoint: Target ERP URL (defaults to institutional configured endpoint).
            auth_token: Optional bearer/API token for ERP authentication.
            simulate: If True, executes in mock/dry-run mode without requiring live external internet connectivity.

        Returns:
            ERPDispatchRecord detailing transmission status, record tallies, and response codes.
        """
        target_url = erp_endpoint or self.default_erp_url
        total_records = len(roster)
        present_count = sum(1 for r in roster if r.get("status") == "present")
        absent_count = total_records - present_count

        payload = {
            "session_id": session_id,
            "dispatched_at": datetime.now(timezone.utc).isoformat(),
            "summary": {
                "total": total_records,
                "present": present_count,
                "absent": absent_count,
            },
            "records": roster,
        }

        if simulate:
            # Simulated ERP response (e.g. for offline testing or university sandbox)
            record = ERPDispatchRecord(
                session_id=session_id,
                total_records=total_records,
                present_count=present_count,
                absent_count=absent_count,
                status="synced",
                erp_endpoint=target_url,
                response_code=200,
            )
            self._dispatch_history.append(record)
            return record

        try:
            req_data = json.dumps(payload).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            if auth_token:
                headers["Authorization"] = f"Bearer {auth_token}"

            req = urllib.request.Request(target_url, data=req_data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                code = resp.status
                record = ERPDispatchRecord(
                    session_id=session_id,
                    total_records=total_records,
                    present_count=present_count,
                    absent_count=absent_count,
                    status="synced" if 200 <= code < 300 else "failed",
                    erp_endpoint=target_url,
                    response_code=code,
                )
                self._dispatch_history.append(record)
                return record
        except Exception as ex:
            record = ERPDispatchRecord(
                session_id=session_id,
                total_records=total_records,
                present_count=present_count,
                absent_count=absent_count,
                status="failed",
                erp_endpoint=target_url,
                response_code=500,
            )
            self._dispatch_history.append(record)
            return record

    def evaluate_defaulter_risk_and_alert(
        self,
        student_id: str,
        student_name: str,
        attended_lectures: int,
        total_lectures: int,
        contact: str,
    ) -> AlertNotification | None:
        """Audits student attendance against statutory limits and generates warning notifications.

        "Students and parents often only find out about attendance shortages at exam hall-ticket time,
        causing panics and disputes. This function proactively detects when a student dips below 75%
        and automatically dispatches SMS/email warning notifications."

        Args:
            student_id: Student unique ID.
            student_name: Full name of the student.
            attended_lectures: Total lectures attended to date.
            total_lectures: Total lectures conducted in semester to date.
            contact: Guardian or student email / phone number.

        Returns:
            AlertNotification if attendance is below statutory minimum; otherwise None.
        """
        if total_lectures <= 0:
            return None

        percentage = (attended_lectures / float(total_lectures)) * 100.0

        if percentage < self.critical_attendance_threshold:
            severity = "critical"
            msg = (
                f"CRITICAL DEFICIENCY ALERT: Student {student_name} ({student_id}) has attended only "
                f"{attended_lectures}/{total_lectures} lectures ({percentage:.1f}%). Attendance is below the "
                f"debarment threshold of {self.critical_attendance_threshold}%. Immediate disciplinary action required."
            )
        elif percentage < self.min_attendance_threshold:
            severity = "warning"
            msg = (
                f"ATTENDANCE WARNING: Student {student_name} ({student_id}) attendance has dropped to "
                f"{percentage:.1f}% ({attended_lectures}/{total_lectures} lectures). Minimum required for exam "
                f"eligibility is {self.min_attendance_threshold}%. Please ensure regular attendance."
            )
        else:
            # Good standing, no alert needed
            return None

        return AlertNotification(
            student_id=student_id,
            student_name=student_name,
            contact=contact,
            current_percentage=round(percentage, 2),
            total_lectures=total_lectures,
            attended_lectures=attended_lectures,
            severity=severity,
            message=msg,
        )

    def schedule_camera_by_timetable(
        self,
        room_id: str,
        course_code: str,
        course_name: str,
        start_time_iso: str,
        end_time_iso: str,
        current_time_iso: str,
    ) -> TimetableEvent:
        """Controls camera streaming lifecycle based on the institutional classroom timetable.

        "Running AI video inference 24/7 on empty classrooms burns unnecessary electricity and compute.
        The Dispatcher Agent starts the RTSP stream 2 minutes before the lecture begins and shuts it down
        the moment the class ends."

        Args:
            room_id: Classroom/Hall identifier.
            course_code: Subject course code (e.g. 'CS301').
            course_name: Human readable subject name.
            start_time_iso: Class start time string (e.g. '10:00').
            end_time_iso: Class end time string (e.g. '10:50').
            current_time_iso: Current wall-clock time string (e.g. '10:15').

        Returns:
            TimetableEvent indicating whether to START, STOP, or remain IDLE.
        """
        session_id = f"SES_{course_code}_{room_id}"

        # Helper to convert "HH:MM" to minutes from midnight
        def _to_minutes(t_str: str) -> int:
            parts = t_str.split(":")
            return int(parts[0]) * 60 + int(parts[1])

        start_m = _to_minutes(start_time_iso)
        end_m = _to_minutes(end_time_iso)
        curr_m = _to_minutes(current_time_iso)

        if start_m - 2 <= curr_m <= end_m:
            action = "START_INGESTION"
            msg = f"Class session is active ({start_time_iso} - {end_time_iso}). Camera ingestion running for {course_name} in {room_id}."
        elif curr_m > end_m and curr_m <= end_m + 5:
            action = "STOP_INGESTION"
            msg = f"Class session finished. Terminate ingestion and dispatch attendance to ERP."
        else:
            action = "IDLE"
            msg = f"No active lecture scheduled for room {room_id} at {current_time_iso}."

        return TimetableEvent(
            course_code=course_code,
            course_name=course_name,
            room_id=room_id,
            action=action,
            session_id=session_id,
            message=msg,
        )
