from fastapi import FastAPI

from app.api import auth
from app.middleware.origin import check_origin

app = FastAPI(title="DocuFlow AI")
app.middleware("http")(check_origin)
app.include_router(auth.router)
