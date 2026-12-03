import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import BusinessId, DbSession
from app.schemas.campaign import CampaignCreate, CampaignRead
from app.services import campaign_service

router = APIRouter()


@router.get("", response_model=list[CampaignRead])
def list_campaigns(
    db: DbSession,
    business_id: BusinessId,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return campaign_service.list_campaigns(db, business_id, skip=skip, limit=limit)


@router.post("", response_model=CampaignRead, status_code=status.HTTP_201_CREATED)
def create_campaign(payload: CampaignCreate, db: DbSession, business_id: BusinessId):
    return campaign_service.create_campaign(db, business_id, payload)


@router.get("/{campaign_id}", response_model=CampaignRead)
def get_campaign(campaign_id: uuid.UUID, db: DbSession, business_id: BusinessId):
    campaign = campaign_service.get_campaign(db, business_id, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign
