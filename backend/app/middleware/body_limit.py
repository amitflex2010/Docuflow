"""Stop oversized requests while they arrive, not after they are on disk."""
import re

from fastapi import HTTPException
from starlette.responses import JSONResponse

from app.services.files import MAX_FILE_BYTES, MAX_FILES

DEFAULT_LIMIT = 1024 * 1024
UPLOAD_LIMIT = MAX_FILES * MAX_FILE_BYTES + DEFAULT_LIMIT
TOO_LARGE = "The request is too large."
UPLOAD_PATHS = re.compile(r"^/api/v1/(documents|(requisitions|rfqs|receipts|inspections)/[0-9a-f-]{36}/attachments|exceptions/[0-9a-f-]{36}/notes)$")
# A supplier uploads its quote files and invoices with its own kind of session.
PORTAL_UPLOAD_PATHS = re.compile(r"^/api/v1/portal/(rfqs/[0-9a-f-]{36}/quote/attachments|orders/[0-9a-f-]{36}/invoices)$")
SESSION_COOKIE = b"docuflow_session="
SUPPLIER_COOKIE = b"docuflow_supplier_session="


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        # Only someone with a session may send a large body; the rest get the small limit.
        cookies = headers.get(b"cookie", b"")
        large = (SESSION_COOKIE in cookies and UPLOAD_PATHS.match(scope["path"])) or (
            SUPPLIER_COOKIE in cookies and PORTAL_UPLOAD_PATHS.match(scope["path"])
        )
        limit = UPLOAD_LIMIT if large else DEFAULT_LIMIT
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
