"""Import every model here so Base.metadata is complete for Alembic autogenerate."""
from app.db.base import Base
from app.models.business import Business, BusinessMembership
from app.models.campaign import Campaign
from app.models.chat import ChatMessage, ChatSession
from app.models.dataset import Dataset, DatasetCampaignStat, DatasetDailyStat, UploadSession
from app.models.metric import CampaignDailyMetric
from app.models.outcome import Outcome
from app.models.recommendation import Recommendation
from app.models.user import User

__all__ = [
    "Base",
    "Business",
    "BusinessMembership",
    "Campaign",
    "CampaignDailyMetric",
    "ChatMessage",
    "ChatSession",
    "Dataset",
    "DatasetCampaignStat",
    "DatasetDailyStat",
    "Outcome",
    "Recommendation",
    "UploadSession",
    "User",
]
