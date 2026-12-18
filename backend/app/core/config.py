from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode


class Settings(BaseSettings):
    database_url: str
    # Only migrations and tests are given this.
    owner_database_url: str | None = None
    # What supplier portal requests connect as: a role that can see only RFQ data addressed to the supplier.
    supplier_database_url: str | None = None
    redis_url: str
    s3_endpoint: str
    s3_public_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str = "docuflow-documents"
    # Given to the worker only.
    openai_api_key: str = ""
    openai_model: str = "gpt-6-luna"
    # US dollars per million tokens, to show what each reading cost. Left empty, no cost is shown.
    openai_input_usd_per_mtok: str = ""
    openai_output_usd_per_mtok: str = ""
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:5190"]
    cookie_secure: bool = True
    session_hours: int = 12
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    mail_from: str = "DocuFlow <no-reply@docuflow.local>"
    # Used to build the links in emails.
    app_url: str = "http://localhost:5190"

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value):
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value


settings = Settings()
