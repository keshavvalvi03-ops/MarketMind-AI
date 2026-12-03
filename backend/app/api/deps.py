import uuid
from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import Business


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbSession = Annotated[Session, Depends(get_db)]


def get_current_business_id(
    db: DbSession,
    x_business_id: Annotated[uuid.UUID, Header(alias="X-Business-ID")],
) -> uuid.UUID:
    """Resolve the active tenant.

    TEMPORARY: trusts the X-Business-ID header. When auth lands, derive the user
    from the JWT and require a BusinessMembership row for (user, business).
    The rest of the API depends only on this function, so that swap is local.
    """
    exists = db.scalar(
        select(Business.id).where(Business.id == x_business_id, Business.deleted_at.is_(None))
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found")
    return x_business_id


def get_optional_business_id(
    x_business_id: Annotated[str | None, Header(alias="X-Business-ID")] = None,
) -> uuid.UUID | None:
    """Optional tenant header for dataset/upload endpoints that also support single-user local usage."""
    if not x_business_id:
        return None
    try:
        return uuid.UUID(x_business_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid X-Business-ID header") from exc


BusinessId = Annotated[uuid.UUID, Depends(get_current_business_id)]
OptionalBusinessId = Annotated[uuid.UUID | None, Depends(get_optional_business_id)]
