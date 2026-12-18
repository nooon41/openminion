"""Typed evidence and investigation proposals at the model boundary."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    quote: str = Field(min_length=12, max_length=700)
    relation: Literal["supports", "contradicts", "context"]
    origin: str = Field(min_length=2, max_length=200)
    origin_basis: str = Field(min_length=5, max_length=400)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=5, max_length=700)
    status: Literal[
        "documented",
        "corroborated",
        "issuer_statement",
        "single_source",
        "conflicting",
        "unverified",
    ]
    evidence: list[Evidence] = Field(min_length=1, max_length=6)
    explanation: str = Field(max_length=700)


class PriceRelevance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    materiality: Literal["high", "medium", "low", "unclear"]
    novelty: Literal["new", "update", "recap", "unclear"]
    mechanism: str = Field(
        min_length=20,
        max_length=900,
        description="Explain the new fact, financial transmission and scale relative to this company; distinguish evidence from hypotheses.",
    )
    claim_indexes: list[int] = Field(
        max_length=5,
        description="Zero-based indexes of the event claims supporting the materiality assessment.",
    )


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=5, max_length=180)
    event_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    topic: str = Field(min_length=2, max_length=100)
    summary: str = Field(min_length=10, max_length=1000)
    price_relevance: PriceRelevance
    claims: list[Claim] = Field(min_length=1, max_length=5)
    related_event_ids: list[str] = Field(default_factory=list, max_length=6)
    updates_event_id: str | None = None
    context_change: str = Field(max_length=1200)
    short_term: str = Field(max_length=900)
    long_term: str = Field(max_length=900)
    uncertainties: list[str] = Field(min_length=1, max_length=5)
    watch_next: list[str] = Field(min_length=1, max_length=5)

    @field_validator("event_date")
    @classmethod
    def validate_event_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value


class Investigation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str
    overview: str = Field(min_length=10, max_length=1600)
    events: list[Event] = Field(min_length=1, max_length=3)
    limitations: list[str] = Field(min_length=1, max_length=8)


class ClaimReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_index: int = Field(ge=0)
    claim_index: int = Field(ge=0)


class ConsensusPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=10, max_length=900)
    references: list[ClaimReference] = Field(min_length=1, max_length=6)


class DailyBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    summary: str = Field(min_length=20, max_length=1600)
    fact_consensus: Literal["aligned", "mixed", "insufficient"]
    impact_consensus: Literal["aligned", "mixed", "insufficient"]
    confidence: Literal["high", "medium", "low"]
    agreements: list[ConsensusPoint] = Field(max_length=5)
    disagreements: list[ConsensusPoint] = Field(max_length=5)
    historical_context: list[ConsensusPoint] = Field(max_length=4)
    developments: list[Event] = Field(max_length=3)
    short_term: str = Field(min_length=20, max_length=900)
    long_term: str = Field(min_length=20, max_length=900)
    limitations: list[str] = Field(min_length=1, max_length=8)

    @field_validator("day")
    @classmethod
    def validate_day(cls, value: str) -> str:
        date.fromisoformat(value)
        return value
