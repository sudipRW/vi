"""
Admin routes — internal VI team only.
Requires a subscriber JWT with role=admin.

Covers:
  - Lead pipeline view (all leads, filter by score/tier)
  - Lead brief — sales-ready summary matching spec output format
  - Chatbot session viewer
  - Deal editorial queue (unverified deals waiting for review)
  - Trigger MCA ingestion manually
"""
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user_id
from app.db.session import get_db
from app.models.models import ChatbotSession, Deal, Lead, User
from app.schemas.schemas import LeadBrief

router = APIRouter()


async def require_admin(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> str:
    user = await db.get(User, user_id)
    if not user or user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user_id


# ── Lead pipeline ─────────────────────────────────────────────────────────────

@router.get("/leads")
async def list_leads(
    score: Optional[str] = None,         # high | medium | low
    tier: Optional[str] = None,          # trial | preview | blocked
    demo_booked: Optional[bool] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    admin: str = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """All leads in the pipeline with optional filters."""
    q = select(Lead).order_by(Lead.created_at.desc())
    if score:
        q = q.where(Lead.score == score)
    if tier:
        q = q.where(Lead.access_tier == tier)
    if demo_booked is not None:
        q = q.where(Lead.demo_booked == demo_booked)
    q = q.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(q)
    leads = result.scalars().all()
    return [
        {
            "id": str(l.id), "email": l.email, "name": l.name,
            "organisation": l.organisation, "role": l.role,
            "sector": l.sector, "use_case": l.use_case, "timeline": l.timeline,
            "score": l.score, "access_tier": l.access_tier,
            "demo_booked": l.demo_booked, "original_query": l.original_query,
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in leads
    ]


@router.get("/leads/{lead_id}/brief", response_model=LeadBrief)
async def lead_brief(
    lead_id: UUID,
    admin: str = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Sales-ready brief for a single lead.
    Matches the spec output format:
      Name / Email / What they're looking for / Sample data shown /
      Full conversation summary / Demo guide for sales rep.
    """
    lead = await db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    # Try to find linked chatbot session for richer context
    session = await db.scalar(
        select(ChatbotSession).where(ChatbotSession.lead_id == lead_id)
    )

    # Build a human-readable "what they want" summary
    what_they_want = _summarise_intent(lead, session)

    return LeadBrief(
        name=lead.name,
        email=lead.email,
        organisation=lead.organisation,
        role=lead.role,
        sector=lead.sector,
        use_case=lead.use_case,
        what_they_want=what_they_want,
        sample_data_shown=session.sample_data_shown if session else {},
        lead_score=lead.score,
        access_tier=lead.access_tier,
        conversation_summary=lead.score_reasoning,
        demo_guide=lead.demo_guide,
        demo_booked=lead.demo_booked,
    )


@router.get("/leads/funnel")
async def lead_funnel(
    admin: str = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Conversion funnel numbers.
    Shows the full journey: chatbot completed → scored → demo booked.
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

    # Chatbot funnel — how many sessions reached each step
    step_rows = await db.execute(
        select(ChatbotSession.current_step, func.count(ChatbotSession.id))
        .group_by(ChatbotSession.current_step)
    )
    by_step = {r.current_step: r[1] for r in step_rows if r.current_step}

    total_sessions = await db.scalar(select(func.count(ChatbotSession.id))) or 0
    converted_sessions = await db.scalar(
        select(func.count(ChatbotSession.id)).where(ChatbotSession.converted == True)  # noqa: E712
    ) or 0

    high = by_score.get("high", 0)

    return {
        "total_leads": total,
        "by_score": by_score,
        "by_tier": by_tier,
        "demos_booked": demos,
        "demo_conversion_rate": round(demos / high, 4) if high else 0,
        "overall_conversion_rate": round(demos / total, 4) if total else 0,
        "chatbot_sessions": {
            "total": total_sessions,
            "converted": converted_sessions,
            "completion_rate": round(converted_sessions / total_sessions, 4) if total_sessions else 0,
            "by_step": by_step,
        },
    }


# ── Chatbot session viewer ────────────────────────────────────────────────────

@router.get("/sessions")
async def list_sessions(
    converted: Optional[bool] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    admin: str = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """All chatbot sessions — useful for drop-off analysis."""
    q = select(ChatbotSession).order_by(ChatbotSession.created_at.desc())
    if converted is not None:
        q = q.where(ChatbotSession.converted == converted)
    q = q.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(q)
    sessions = result.scalars().all()
    return [
        {
            "session_id": s.session_id,
            "name": s.name, "email": s.email, "organisation": s.organisation,
            "role": s.role, "use_case": s.use_case, "sector": s.sector,
            "current_step": s.current_step,
            "converted": s.converted,
            "conversion_action": s.conversion_action,
            "lead_id": str(s.lead_id) if s.lead_id else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in sessions
    ]


# ── Deal editorial queue ──────────────────────────────────────────────────────

@router.get("/deals/unverified")
async def unverified_deals(
    provenance: Optional[str] = None,    # mca | scraped
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    admin: str = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Deals waiting for editorial verification before going live."""
    q = select(Deal).where(Deal.editorial_verified == False)  # noqa: E712
    if provenance:
        q = q.where(Deal.provenance == provenance)
    q = q.order_by(Deal.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(q)
    return result.scalars().all()


@router.post("/deals/{deal_id}/verify")
async def verify_deal(
    deal_id: UUID,
    admin: str = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Mark a deal as editorially verified — makes it visible to all tiers."""
    deal = await db.get(Deal, deal_id)
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found")
    deal.editorial_verified = True
    await db.flush()
    return {"deal_id": str(deal_id), "editorial_verified": True}


# ── MCA ingestion trigger ─────────────────────────────────────────────────────

@router.post("/ingest/mca")
async def trigger_mca(
    s3_key: str,
    admin: str = Depends(require_admin),
):
    """Manually trigger MCA pipeline for a specific S3 key (for re-processing or testing)."""
    from app.workers.mca_ingestion import process_mca_filing
    result = await process_mca_filing(s3_key)
    return result


# ── Helpers ───────────────────────────────────────────────────────────────────

def _summarise_intent(lead: Lead, session) -> str:
    """Build a plain-English summary of what the lead wants."""
    parts = []
    if lead.role:
        parts.append(lead.role)
    if lead.use_case:
        parts.append(f"looking to {lead.use_case.lower()}")
    if lead.sector:
        parts.append(f"in {lead.sector}")
    if session and session.deal_size:
        parts.append(f"deal size {session.deal_size}")
    if session and session.open_criteria:
        parts.append(f"criteria: {session.open_criteria}")
    if lead.timeline:
        parts.append(f"timeline: {lead.timeline.replace('_', ' ')}")
    return ". ".join(parts) if parts else "No details captured."


async def require_admin(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> str:
    user = await db.get(User, user_id)
    if not user or user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user_id
