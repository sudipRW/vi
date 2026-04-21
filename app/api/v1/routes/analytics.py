"""
Analytics — event ingestion for the chatbot funnel.

Events tracked:
  chatbot_started     → visitor opened the chatbot
  chatbot_answer      → answered one question (which Q, what answer)
  chatbot_abandoned   → closed without completing (which question they stopped at)
  chatbot_completed   → all 4 questions answered, lead captured
  search              → NLP search executed (tier, query)
  deal_view           → individual deal viewed (tier, deal_id)

These write to Kafka → ClickHouse so the VI team can see:
  - Drop-off rate per chatbot question
  - Which sectors trigger most chatbot completions
  - Conversion rate from lead score to demo booking
"""
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user_id
from app.db.session import get_db
from app.models.models import Lead
from app.schemas.schemas import AnalyticsEvent, LeadStats

router = APIRouter()


@router.post("/events", status_code=202)
async def track_event(body: AnalyticsEvent):
    """
    Ingest a single analytics event.
    No auth required — anonymous visitor events are tracked too (chatbot_started, etc.)
    In production: produce to Kafka topic vi.analytics.events → ClickHouse.
    """
    event = {
        "event_type": body.event_type,
        "session_id": body.session_id,
        "properties": body.properties,
        "ts": (body.timestamp or datetime.now(timezone.utc)).isoformat(),
    }
    await _produce(event)
    return {"status": "accepted"}


@router.post("/events/batch", status_code=202)
async def track_events_batch(events: list[AnalyticsEvent]):
    """Batch event ingest — send all chatbot answers in one call if preferred."""
    if len(events) > 100:
        raise HTTPException(status_code=400, detail="Max 100 events per batch")
    for e in events:
        await _produce({
            "event_type": e.event_type,
            "session_id": e.session_id,
            "properties": e.properties,
            "ts": (e.timestamp or datetime.now(timezone.utc)).isoformat(),
        })
    return {"status": "accepted", "count": len(events)}


@router.get("/leads/stats", response_model=LeadStats)
async def lead_stats(
    caller: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    VI team dashboard — conversion funnel stats.
    Shows how leads flow from chatbot → score → demo → conversion.
    """
    total = await db.scalar(select(func.count(Lead.id))) or 0

    score_rows = await db.execute(
        select(Lead.score, func.count(Lead.id)).group_by(Lead.score)
    )
    by_score = {r.score: r.count for r in score_rows if r.score}

    tier_rows = await db.execute(
        select(Lead.access_tier, func.count(Lead.id)).group_by(Lead.access_tier)
    )
    by_tier = {r.access_tier: r.count for r in tier_rows if r.access_tier}

    demos = await db.scalar(
        select(func.count(Lead.id)).where(Lead.demo_booked == True)  # noqa: E712
    ) or 0

    return LeadStats(
        total=total,
        by_score=by_score,
        by_tier=by_tier,
        demos_booked=demos,
        conversion_rate=round(demos / total, 4) if total else 0.0,
    )


async def _produce(event: dict) -> None:
    """
    Produce event to Kafka.
    Placeholder — wire up aiokafka AIOKafkaProducer here when ready.
    """
    pass
