from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.endpoints.resources import router as resources_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.agents import router as agents_router
from app.api.v1.websockets.routes import router as websocket_router
from app.core.config import get_settings
from app.core.database import lifespan_database


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with lifespan_database(get_settings()) as database:
        app.state.database = database
        yield


from fastapi.middleware.cors import CORSMiddleware

tags_metadata = [
    {
        "name": "Authentication",
        "description": "User login, JWT Bearer token generation, and current profile verification.",
    },
    {
        "name": "Students",
        "description": "Student management, registration, baseline photos, and multi-angle face gallery assets.",
    },
    {
        "name": "Teachers",
        "description": "Faculty profiles, authentication credentials, and course assignments.",
    },
    {
        "name": "Classes",
        "description": "Course catalog, department curricula, and academic class schedules.",
    },
    {
        "name": "Cameras",
        "description": "Edge device registration, IP/RTSP camera feeds, and classroom stream mapping.",
    },
    {
        "name": "Sessions",
        "description": "Active classroom attendance sessions, subject assignments, and session timers.",
    },
    {
        "name": "Attendance",
        "description": "Attendance log ingestion, verification timestamps, and student attendance records.",
    },
    {
        "name": "AI Agents",
        "description": "Autonomous AI agent operations (Anti-Proxy & Liveness, ERP Dispatcher & Alerts, Faculty Copilot & Dispute Dossiers).",
    },
    {
        "name": "Logs",
        "description": "System event logs, audit trails, and administrative action records.",
    },
    {
        "name": "System Health",
        "description": "Service heartbeat checks, deployment status, and Computer Vision engine mode.",
    },
]

app = FastAPI(
    title=get_settings().app_name,
    version="1.0.0",
    lifespan=lifespan,
    openapi_tags=tags_metadata,
)

# Enable CORS for Angular frontend (development on localhost:4200 and custom origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4200",
        "http://127.0.0.1:4200",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(resources_router)
app.include_router(auth_router)
app.include_router(agents_router)
app.include_router(websocket_router)


@app.get("/health", tags=["System Health"], summary="Service Health & Diagnostic Status")
async def health() -> dict[str, str]:
    return {"status": "ok", "mode": get_settings().cv_mode}