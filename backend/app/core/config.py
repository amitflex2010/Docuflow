from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode


class Settings(BaseSettings):
    database_url: str
    # Only migrations and tests are given this.
    owner_database_url: str | None = None
    redis_url: str
    s3_endpoint: str
    s3_public_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str = "docuflow-documents"
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:5190"]
    cookie_secure: bool = True
    session_hours: int = 12

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value):
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value


settings = Settings()
