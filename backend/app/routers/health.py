from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app import platform_version
from app.config import settings
from app.db import SessionLocal

router = APIRouter(prefix="/api", tags=["Health"])


class HealthStatus(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"status": "ok", "database": "connected", "version": "0.3.0", "list_page_size": 10}]}
    )

    status: Literal["ok"] = Field(description="Always 'ok' — the process is up and answering requests.")
    database: Literal["connected", "error"] = Field(
        description="Result of a real `SELECT 1` against the database, checked on every call."
    )
    version: str = Field(description="The running API version.")
    list_page_size: int = Field(default=10, description="LIST_PAGE_SIZE: how many items a list shows before 'Show more', and the size above which it gets a filter box. The UI reads it once at start.")
    platform_update: str | None = Field(default=None, description="Set once the admin has updated the database while "
                                                                  "this backend runs (app.platform_version): what to do. "
                                                                  "Until then, this backend refuses changes.")


@router.get(
    "/health",
    response_model=HealthStatus,
    summary="Check API and database health",
    response_description="The API is up. `database` reflects whether it can currently reach Postgres.",
    tags=["Health"],
    operation_id="get_health",
)
def health() -> HealthStatus:
    """
    Always returns **200**, even when the database is unreachable — `database`
    switches to `"error"` instead, so the UI can render a degraded state
    rather than treating this endpoint itself as down.
    """
    database_status = "connected"
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        database_status = "error"
    finally:
        db.close()

    changed = platform_version.updated()
    return HealthStatus(status="ok", database=database_status, version="0.3.0",
                        list_page_size=settings.list_page_size, platform_update=changed["message"] if changed else None)
