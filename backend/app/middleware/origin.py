"""Refuse state-changing requests that a browser sends on behalf of another site."""
from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.config import settings

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


async def check_origin(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in UNSAFE_METHODS and origin is not None and origin not in settings.allowed_origins:
        return JSONResponse({"detail": "Request origin is not allowed."}, status_code=403)
    return await call_next(request)
