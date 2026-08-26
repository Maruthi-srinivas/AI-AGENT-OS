import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.metrics import HTTP_LATENCY
from app.core.telemetry import current_trace_id

logger = logging.getLogger("gateway.request")

REQUEST_ID_HEADER = "x-request-id"
_ID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        duration_s = time.perf_counter() - started
        duration_ms = round(duration_s * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        path = _ID_RE.sub(":id", request.url.path)
        try:
            HTTP_LATENCY.labels(method=request.method, path=path, status=str(response.status_code)).observe(duration_s)
        except Exception:
            pass
        extra = {
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": duration_ms,
        }
        trace_id = current_trace_id()
        if trace_id:
            extra["trace_id"] = trace_id
        logger.info("request", extra=extra)
        return response
