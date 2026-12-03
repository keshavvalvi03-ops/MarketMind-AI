from fastapi import APIRouter

from app.api.v1.endpoints import analytics, campaigns, chat, datasets, health, marketing, uploads

api_router = APIRouter()

api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(campaigns.router, prefix="/campaigns", tags=["campaigns"])
api_router.include_router(analytics.router, prefix="/analytics", tags=["analytics"])

api_router.include_router(marketing.router, prefix="/marketing", tags=["marketing analytics"])
api_router.include_router(uploads.router, prefix="/uploads", tags=["uploads"])
api_router.include_router(datasets.router, prefix="/datasets", tags=["datasets"])
api_router.include_router(chat.router, prefix="/chat", tags=["chatbot"])
