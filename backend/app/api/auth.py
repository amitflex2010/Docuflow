from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.schemas.auth import RegisterRequest, RegisterResponse
from app.services import accounts

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", status_code=201, response_model=RegisterResponse)
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    try:
        user, tenant = accounts.register(db, body.email, body.password, body.full_name, body.organization_name)
    except accounts.EmailTaken:
        raise HTTPException(409, "An account with this email already exists.")
    db.commit()
    return RegisterResponse(user_id=user.id, tenant_id=tenant.id)
