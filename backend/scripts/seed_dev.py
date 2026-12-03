"""Create a demo user, business and 30 days of metrics. Dev only.

    python -m scripts.seed_dev
Prints the business id to put in frontend/.env as VITE_BUSINESS_ID.
"""
import random
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from app.core.config import settings
from app.db.queries import upsert_daily_metrics
from app.db.session import SessionLocal
from app.models import Business, BusinessMembership, Campaign, User
from app.models.enums import CampaignChannel, CampaignStatus, MembershipRole

if settings.is_production:
    raise SystemExit("seed_dev refuses to run in production")

random.seed(7)

with SessionLocal() as db:
    business = db.scalar(select(Business).where(Business.slug == "demo-co"))
    if business is None:
        user = db.scalar(select(User).where(func.lower(User.email) == "demo@marketmind.dev"))
        if user is None:
            # Placeholder hash: this account cannot log in until auth sets a real one.
            user = User(email="demo@marketmind.dev", hashed_password="!unusable", full_name="Demo User")
            db.add(user)
        business = Business(name="Demo Co", slug="demo-co")
        db.add(business)
        db.flush()
        db.add(BusinessMembership(user=user, business=business, role=MembershipRole.OWNER))

        campaigns = [
            Campaign(business_id=business.id, name=n, channel=c, status=CampaignStatus.ACTIVE,
                     budget=Decimal(b), created_by_id=user.id)
            for n, c, b in [("Brand search", CampaignChannel.SEARCH, "50000"),
                            ("Retargeting", CampaignChannel.SOCIAL, "30000"),
                            ("Newsletter", CampaignChannel.EMAIL, "5000")]
        ]
        db.add_all(campaigns)
        db.commit()

        today = date.today()
        rows = []
        for c in campaigns:
            for i in range(30):
                impressions = random.randint(8_000, 20_000)
                clicks = int(impressions * random.uniform(0.01, 0.05))
                conversions = round(clicks * random.uniform(0.02, 0.08), 2)
                spend = round(clicks * random.uniform(8, 25), 2)
                rows.append({
                    "campaign_id": c.id, "metric_date": today - timedelta(days=30 - i),
                    "spend": spend, "impressions": impressions, "clicks": clicks,
                    "conversions": conversions, "revenue": round(conversions * random.uniform(600, 1500), 2),
                    "source": "seed",
                })
        upsert_daily_metrics(db, business.id, rows)

    print(f"Demo business id: {business.id}")
