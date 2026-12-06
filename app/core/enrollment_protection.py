import asyncio
import math
import time
from collections import deque

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


MAX_ENROLLMENT_PHOTO_CHARS = 8_000_000
ENROLLMENT_REQUEST_BODY_LIMITS = {
    "/api/v1/students/me/enrollment/challenge": 4 * 1024,
    "/api/v1/students/me/enrollment/challenge/step": 8 * 1024 * 1024,
    "/api/v1/students/me/enroll": 40 * 1024 * 1024,
}


class EnrollmentRequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        limit = ENROLLMENT_REQUEST_BODY_LIMITS.get(scope.get("path", ""))
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or limit is None
        ):
            await self.app(scope, receive, send)
            return

        content_length = next(
            (
                value
                for name, value in scope.get("headers", [])
                if name.lower() == b"content-length"
            ),
            None,
        )
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                await JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header"},
                )(scope, receive, send)
                return
            if declared_length < 0:
                await JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header"},
                )(scope, receive, send)
                return
            if declared_length > limit:
                await self._body_too_large(scope, receive, send)
                return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _RequestBodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _RequestBodyTooLarge:
            await self._body_too_large(scope, receive, send)

    @staticmethod
    async def _body_too_large(
        scope: Scope, receive: Receive, send: Send
    ) -> None:
        await JSONResponse(
            status_code=413,
            content={"detail": "Enrollment request body exceeds the allowed size"},
        )(scope, receive, send)


class _RequestBodyTooLarge(Exception):
    pass


class EnrollmentRateLimiter:
    # shortcut: process-local limits; use shared storage when running multiple workers.
    def __init__(self, max_requests: int = 15, window_seconds: int = 600) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def retry_after(self, account_id: str) -> int | None:
        now = time.monotonic()
        async with self._lock:
            requests = self._requests.setdefault(account_id, deque())
            while requests and now - requests[0] >= self.window_seconds:
                requests.popleft()
            if len(requests) >= self.max_requests:
                return max(1, math.ceil(self.window_seconds - (now - requests[0])))
            requests.append(now)
        return None
