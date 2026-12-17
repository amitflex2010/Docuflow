"""Stop oversized requests while they arrive, not after they are on disk."""
import re

from fastapi import HTTPException
from starlette.responses import JSONResponse

from app.services.files import MAX_FILE_BYTES, MAX_FILES

DEFAULT_LIMIT = 1024 * 1024
UPLOAD_LIMIT = MAX_FILES * MAX_FILE_BYTES + DEFAULT_LIMIT
TOO_LARGE = "The request is too large."
UPLOAD_PATHS = re.compile(r"^/api/v1/(documents|requisitions/[0-9a-f-]{36}/attachments)$")
SESSION_COOKIE = b"docuflow_session="


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        # Only someone with a session may send a large body; the rest get the small limit.
        signed_in = SESSION_COOKIE in headers.get(b"cookie", b"")
        limit = UPLOAD_LIMIT if signed_in and UPLOAD_PATHS.match(scope["path"]) else DEFAULT_LIMIT
        declared = headers.get(b"content-length", b"")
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
