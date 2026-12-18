import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from app.api import approvals, auth, documents, exceptions, health, inspections, invitations, masters, portal, purchase_orders, receipts, requisitions, rfqs, settings, suppliers, tenancy
from app.core.logging import configure_logging
from app.middleware.body_limit import BodyLimit
from app.middleware.origin import check_origin
from app.middleware.request_log import log_request
from app.services.storage import get_storage

configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        get_storage().ensure_bucket()
    except Exception:
        # Start anyway; /health/ready reports storage as down.
        logging.getLogger("docuflow").exception("could not prepare the storage bucket")
    yield


app = FastAPI(title="DocuFlow AI", lifespan=lifespan)
# The last middleware added runs first, so refused requests are logged too.
app.add_middleware(BodyLimit)
app.middleware("http")(check_origin)
app.middleware("http")(log_request)
app.include_router(auth.router)
app.include_router(tenancy.router)
app.include_router(invitations.router)
app.include_router(settings.router)
app.include_router(masters.router)
app.include_router(suppliers.router)
app.include_router(requisitions.router)
app.include_router(approvals.router)
app.include_router(rfqs.router)
app.include_router(portal.router)
app.include_router(purchase_orders.router)
app.include_router(receipts.router)
app.include_router(inspections.router)
app.include_router(health.router)
app.include_router(documents.router)
app.include_router(exceptions.router)


@app.exception_handler(DataError)
async def unstorable_text(request, error: DataError):
    """Text the database cannot hold (a NUL character, for one) is the caller's mistake, not a crash."""
    return JSONResponse({"detail": "The text contains characters that cannot be stored."}, status_code=422)
