"""One line per request. Never logs headers, cookies, query strings or bodies."""
import logging
import time
import uuid

from fastapi import Request

logger = logging.getLogger("docuflow.request")


async def log_request(request: Request, call_next):
    request_id = uuid.uuid4().hex
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        logger.info(
            "request",
            extra={
                "fields": {
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            },
        )
