"""Stop oversized requests while they arrive, not after they are on disk."""
from fastapi import HTTPException
from starlette.responses import JSONResponse

from app.services.files import MAX_FILE_BYTES, MAX_FILES

DEFAULT_LIMIT = 1024 * 1024
UPLOAD_LIMIT = MAX_FILES * MAX_FILE_BYTES + DEFAULT_LIMIT
TOO_LARGE = "The request is too large."


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = UPLOAD_LIMIT if scope["path"] == "/api/v1/documents" else DEFAULT_LIMIT
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, limited_receive, send)
