"""Domain enums.

Stored as VARCHAR + CHECK constraint (``native_enum=False``) rather than native
PostgreSQL ENUM types: adding a value is then a plain constraint swap in a
migration, with no ``ALTER TYPE ... ADD VALUE`` transaction caveats.
"""
import enum

from sqlalchemy import Enum as SAEnum


def db_enum(enum_cls: type[enum.Enum], name: str) -> SAEnum:
    return SAEnum(
        enum_cls,
        name=name,                # -> CHECK constraint ck_<table>_<name>
        native_enum=False,
        create_constraint=True,
        length=32,
        validate_strings=True,
        values_callable=lambda e: [m.value for m in e],  # store "active", not "ACTIVE"
    )


class MembershipRole(enum.StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"


class AdPlatform(enum.StrEnum):
    GOOGLE_ADS = "google_ads"
    META_ADS = "meta_ads"
    LINKEDIN_ADS = "linkedin_ads"
    TIKTOK_ADS = "tiktok_ads"
    MANUAL = "manual"


class CampaignChannel(enum.StrEnum):
    SEARCH = "search"
    SOCIAL = "social"
    EMAIL = "email"
    DISPLAY = "display"
    VIDEO = "video"
    AFFILIATE = "affiliate"
    OTHER = "other"


class CampaignStatus(enum.StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class RecommendationType(enum.StrEnum):
    OPPORTUNITY = "opportunity"
    FAILURE = "failure"


class RecommendationCategory(enum.StrEnum):
    BUDGET_REALLOCATION = "budget_reallocation"
    BID_ADJUSTMENT = "bid_adjustment"
    AUDIENCE_EXPANSION = "audience_expansion"
    CREATIVE_FATIGUE = "creative_fatigue"
    UNDERPERFORMING_CAMPAIGN = "underperforming_campaign"
    OVERSPEND = "overspend"
    CONVERSION_DROP = "conversion_drop"
    TRACKING_ISSUE = "tracking_issue"
    OTHER = "other"


class Severity(enum.StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RecommendationStatus(enum.StrEnum):
    OPEN = "open"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    APPLIED = "applied"
    EXPIRED = "expired"


class ChatRole(enum.StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class OutcomeStatus(enum.StrEnum):
    PENDING = "pending"
    MEASURING = "measuring"
    MEASURED = "measured"
    INCONCLUSIVE = "inconclusive"
