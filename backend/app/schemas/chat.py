from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.marketing import MarketingRecord


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatContext(BaseModel):
    model_config = ConfigDict(extra="ignore")
    campaign: str | None = Field(default=None, max_length=200)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    dataset_id: str | None = Field(default=None, min_length=1, max_length=64)
    records: list[MarketingRecord] | None = None
    # Returned by the previous answer; lets follow-ups like "what about it?" resolve to a campaign.
    context: ChatContext | None = None
    # Recent turns, used only by the optional LLM for conversational continuity.
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)
    currency_symbol: str = Field(default="₹", min_length=1, max_length=4)

    @model_validator(mode="after")
    def require_source(self):
        if self.dataset_id:
            return self
        if not self.records:
            raise ValueError("Provide either dataset_id or a non-empty records list.")
        return self
