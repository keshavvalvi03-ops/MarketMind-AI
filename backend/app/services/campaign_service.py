import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Campaign
from app.schemas.campaign import CampaignCreate


def list_campaigns(db: Session, business_id: uuid.UUID, *, skip: int = 0, limit: int = 50) -> list[Campaign]:
    stmt = (
        select(Campaign)
        .where(Campaign.business_id == business_id)
        .order_by(Campaign.created_at.desc(), Campaign.id)
        .offset(skip)
        .limit(limit)
    )
    return list(db.scalars(stmt))


def get_campaign(db: Session, business_id: uuid.UUID, campaign_id: uuid.UUID) -> Campaign | None:
    # Filter on BOTH keys: a valid id from another tenant must look like a 404.
    stmt = select(Campaign).where(Campaign.id == campaign_id, Campaign.business_id == business_id)
    return db.scalar(stmt)


def create_campaign(db: Session, business_id: uuid.UUID, data: CampaignCreate) -> Campaign:
    campaign = Campaign(**data.model_dump(), business_id=business_id)
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return campaign
