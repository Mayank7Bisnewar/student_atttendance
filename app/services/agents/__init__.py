"""Autonomous AI Agents Package for Real-Time Student Attendance.

This package houses all 5 specialized autonomous runtime agents:
1. VisionIngestionAgent (The 'Eye'): 24/7 camera stream ingestion, ByteTrack tracking, and feature extraction.
2. BiometricHarvesterAgent (The 'Curator'): FQA evaluation and zero-tagging multi-angle gallery enrichment.
3. AntiProxyAgent (The 'Judge'): Anti-spoofing, cross-room collision detection, and duration auditing.
4. ERPDispatcherAgent (The 'Dispatcher'): Automatic ERP synchronization and low-attendance alerting.
5. DisputeCopilotAgent (The 'Assistant'): Natural language conversational copilot and dispute resolution audit dossiers.

Plus the Master Coordinator:
- MultiAgentOrchestrator: Ties the Eye, Curator, Judge, Dispatcher, and Assistant together.
"""

from app.services.agents.vision_ingestion_agent import VisionIngestionAgent, TrackletEvent
from app.services.agents.biometric_harvester_agent import BiometricHarvesterAgent, HarvestDecision
from app.services.agents.anti_proxy_agent import AntiProxyAgent, AntiProxyVerdict
from app.services.agents.erp_dispatcher_agent import ERPDispatcherAgent, AlertNotification, TimetableEvent
from app.services.agents.dispute_copilot_agent import DisputeCopilotAgent, CopilotResponse
from app.services.agents.orchestrator import MultiAgentOrchestrator, FrameIngestionResult

__all__ = [
    "VisionIngestionAgent",
    "TrackletEvent",
    "BiometricHarvesterAgent",
    "HarvestDecision",
    "AntiProxyAgent",
    "AntiProxyVerdict",
    "ERPDispatcherAgent",
    "AlertNotification",
    "TimetableEvent",
    "DisputeCopilotAgent",
    "CopilotResponse",
    "MultiAgentOrchestrator",
    "FrameIngestionResult",
]
