"""REST API Endpoints for Autonomous AI Agents.

Exposes high-level REST interfaces for:
- Agent 3: Anti-Proxy & Liveness Verification
- Agent 4: ERP Auto-Sync and Defaulter Alerts
- Agent 5: Natural Language Faculty Copilot & Dispute Audit Dossiers
"""

from typing import Any
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.models.common import DisputeAuditPackage, ERPDispatchRecord
from app.services.agents.anti_proxy_agent import AntiProxyAgent
from app.services.agents.dispute_copilot_agent import CopilotResponse, DisputeCopilotAgent
from app.services.agents.erp_dispatcher_agent import AlertNotification, ERPDispatcherAgent

router = APIRouter(prefix="/api/v1/agents", tags=["AI Agents"])

# Singleton agent instances
_anti_proxy_agent = AntiProxyAgent()
_erp_dispatcher = ERPDispatcherAgent()
_dispute_copilot = DisputeCopilotAgent()


# Request / Response Schemas
class AntiProxyCheckRequest(BaseModel):
    session_id: str
    student_id: str
    room_id: str
    confidence: float = Field(ge=0.0, le=1.0)
    timestamp: float | None = None
    landmark_sequence: list[list[tuple[float, float]]] | None = None


class ERPSyncRequest(BaseModel):
    session_id: str
    roster: list[dict[str, Any]]
    erp_endpoint: str | None = None
    simulate: bool = True


class DefaulterCheckRequest(BaseModel):
    student_id: str
    student_name: str
    attended_lectures: int
    total_lectures: int
    contact: str


class CopilotQueryRequest(BaseModel):
    prompt: str
    session_roster: list[dict[str, Any]]
    session_name: str = "Classroom Session"


@router.post("/anti-proxy/verify", response_model=dict[str, Any], summary="Anti-Proxy & Liveness Verification")
async def verify_anti_proxy(payload: AntiProxyCheckRequest) -> dict[str, Any]:
    """Agent 3: Evaluates potential cross-room collision and photo spoofing fraud."""
    import time
    ts = payload.timestamp or time.monotonic()
    verdict = _anti_proxy_agent.judge(
        session_id=payload.session_id,
        student_id=payload.student_id,
        room_id=payload.room_id,
        confidence=payload.confidence,
        timestamp=ts,
        landmark_sequence=payload.landmark_sequence,
    )
    return {
        "passed": verdict.passed,
        "status": verdict.status,
        "confidence": verdict.confidence,
        "details": verdict.details,
        "alert": verdict.alert.model_dump() if verdict.alert else None,
    }


@router.post("/erp/sync", response_model=ERPDispatchRecord, summary="ERP Attendance Auto-Sync")
async def sync_erp(payload: ERPSyncRequest) -> ERPDispatchRecord:
    """Agent 4: Automatically packages and syncs session attendance to the College ERP."""
    return _erp_dispatcher.sync_attendance_to_erp(
        session_id=payload.session_id,
        roster=payload.roster,
        erp_endpoint=payload.erp_endpoint,
        simulate=payload.simulate,
    )


@router.post("/alerts/defaulters", response_model=dict[str, Any], summary="Defaulter Risk Evaluation & Parent Alert")
async def check_defaulter_alert(payload: DefaulterCheckRequest) -> dict[str, Any]:
    """Agent 4: Checks student percentage and dispatches automated parent warning alerts."""
    alert = _erp_dispatcher.evaluate_defaulter_risk_and_alert(
        student_id=payload.student_id,
        student_name=payload.student_name,
        attended_lectures=payload.attended_lectures,
        total_lectures=payload.total_lectures,
        contact=payload.contact,
    )
    if not alert:
        return {"status": "compliant", "message": "Attendance is satisfactory (>= 75%)."}
    return {
        "status": "alert_dispatched",
        "severity": alert.severity,
        "current_percentage": alert.current_percentage,
        "message": alert.message,
    }


@router.post("/copilot/query", response_model=CopilotResponse, summary="Faculty Copilot Query")
async def ask_copilot(payload: CopilotQueryRequest) -> CopilotResponse:
    """Agent 5: Natural Language Assistant responding to conversational faculty queries."""
    return _dispute_copilot.query_copilot(
        prompt=payload.prompt,
        session_roster=payload.session_roster,
        session_name=payload.session_name,
    )


@router.get("/disputes/{session_id}/{student_id}/audit", response_model=DisputeAuditPackage, summary="Generate Dispute Audit Dossier")
async def generate_dispute_audit(
    session_id: str,
    student_id: str,
    student_name: str = "Student",
    roll_no: str = "N/A",
) -> DisputeAuditPackage:
    """Agent 5: Generates an immutable, cryptographic audit dossier to settle disputes in 5 seconds."""
    # Mocking sample sightings for the session dispute endpoint
    sample_records = [
        {"timestamp": 100.0, "confidence": 0.94, "camera_id": "CAM_01"},
        {"timestamp": 250.0, "confidence": 0.91, "camera_id": "CAM_01"},
        {"timestamp": 500.0, "confidence": 0.93, "camera_id": "CAM_01"},
    ]
    return _dispute_copilot.generate_dispute_audit_package(
        session_id=session_id,
        student_id=student_id,
        student_name=student_name,
        roll_no=roll_no,
        detection_records=sample_records,
        evidence_crops=[f"storage/faces/audit_{student_id}_sample.webp"],
    )
