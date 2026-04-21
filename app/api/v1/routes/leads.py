"""
Leads & Chatbot Service — the heart of Phase 1.

Two chatbot modes:
  1. POST /leads/capture       — single-shot (used by the Claude AI chatbot widget)
  2. POST /leads/session/start + POST /leads/step
                               — step-by-step structured flow (button-driven UI)
"""
from uuid import UUID
import uuid as uuid_lib
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_lead_access_token, get_current_user_id
from app.core.config import settings
from app.db.session import get_db
from app.models.models import Lead, ChatbotSession
from app.schemas.schemas import (
    ChatbotAnswers, LeadCaptureResponse,
    SessionStartRequest, SessionStartResponse,
    ChatbotStepRequest, ChatbotStepResponse,
)

router = APIRouter()

# Score → tier mapping
SCORE_TO_TIER = {
    "high":   "trial",    # sees 20 full deals, names + amounts visible
    "medium": "preview",  # sees 10 deals, amounts hidden
    "low":    "blocked",  # sees 5 blurred deals — same as anonymous
}

TIER_MESSAGES = {
    "trial":   "You've unlocked trial access. Explore 20 deals with full details. Book a demo for unlimited access.",
    "preview": "Here's a preview of relevant deals. Book a demo for full valuations and investor data.",
    "blocked": "Based on your profile, we'd like to understand your needs better. Book a demo with our team.",
}

DEMO_URL = "https://calendly.com/ventureintelligence/demo"


@router.post("/capture", response_model=LeadCaptureResponse, status_code=201)
async def capture_lead(
    body: ChatbotAnswers,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Called when the visitor completes the 4-question chatbot.
    Returns an access_token the frontend uses on all subsequent searches.
    """
    from app.services.nlp_service import score_lead

    # 1. LLM scores the lead
    score_result = await score_lead({
        "role":       body.role,
        "sector":     body.sector,
        "use_case":   body.use_case,
        "timeline":   body.timeline,
        "organisation": body.organisation,
    })

    score = score_result.get("score", "low")
    tier  = SCORE_TO_TIER.get(score, "blocked")

    # 2. Save lead to DB
    lead = Lead(
        email=body.email,
        name=body.name,
        organisation=body.organisation,
        role=body.role,
        sector=body.sector,
        use_case=body.use_case,
        timeline=body.timeline,
        score=score,
        score_reasoning=score_result.get("score_reasoning", ""),
        demo_guide=score_result.get("demo_guide", ""),
        access_tier=tier,
        original_query=body.original_query,
    )
    db.add(lead)
    await db.flush()   # get lead.id before background tasks

    # 3. Issue access token encoding the tier
    access_token = create_lead_access_token(
        lead_id=str(lead.id),
        tier=tier,
        sector=body.sector,
    )

    # 4. Fire-and-forget: push to CRM + log analytics event
    background_tasks.add_task(_push_to_crm, lead)
    background_tasks.add_task(_log_lead_event, lead)

    # 5. Return token to frontend — this is what unlocks the data
    return LeadCaptureResponse(
        lead_id=lead.id,
        score=score,
        access_tier=tier,
        access_token=access_token,
        expires_in=settings.LEAD_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        message=TIER_MESSAGES[tier],
        demo_url=DEMO_URL if tier in ("trial", "preview") else DEMO_URL,
        crm_synced=False,  # updated async by background task
    )


@router.post("/{lead_id}/book-demo", status_code=200)
async def book_demo(
    lead_id: UUID,
    calendly_event_uri: str,
    db: AsyncSession = Depends(get_db),
):
    """Called by Calendly webhook when a lead books a demo."""
    lead = await db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    lead.demo_booked = True
    await db.flush()
    return {"status": "demo_booked", "lead_id": str(lead_id)}


@router.get("/{lead_id}")
async def get_lead(
    lead_id: UUID,
    caller: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Internal — used by admin and sales dashboard."""
    lead = await db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


# ── Background tasks ──────────────────────────────────────────────────────────

async def _push_to_crm(lead: Lead) -> None:
    """Push lead to HubSpot. Fire-and-forget."""
    if not settings.HUBSPOT_API_KEY:
        return
    import httpx
    payload = {"properties": {
        "email":        lead.email,
        "firstname":    (lead.name or "").split()[0] if lead.name else "",
        "company":      lead.organisation or "",
        "jobtitle":     lead.role or "",
        "vi_score":     lead.score,
        "vi_tier":      lead.access_tier,
        "vi_sector":    lead.sector,
        "vi_use_case":  lead.use_case,
        "vi_timeline":  lead.timeline,
    }}
    async with httpx.AsyncClient() as client:
        await client.post(
            "https://api.hubapi.com/crm/v3/objects/contacts",
            json=payload,
            headers={
                "Authorization": f"Bearer {settings.HUBSPOT_API_KEY}",
                "Content-Type": "application/json",
            },
        )


async def _log_lead_event(lead: Lead) -> None:
    """Write chatbot_completed analytics event to Kafka → ClickHouse."""
    # In production: produce to Kafka topic vi.analytics.events
    # For now: no-op placeholder
    pass


# ═══════════════════════════════════════════════════════════════════════════════
# Step-by-step chatbot flow
# Used by the structured button-driven UI (not the Claude AI widget)
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/session/start", response_model=SessionStartResponse, status_code=201)
async def start_session(
    body: SessionStartRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Called when the chatbot widget opens.
    Creates or resumes a ChatbotSession for this browser session ID.
    Returns the welcome message and first buttons.
    """
    # Resume if session already exists (page refresh)
    existing = await db.scalar(
        select(ChatbotSession).where(ChatbotSession.session_id == body.session_id)
    )
    if existing and existing.current_step not in ("identity", "converted"):
        # Resume mid-flow
        from app.services.chatbot_service import _build_response
        response = await _build_response(existing, existing.current_step, db)
        return SessionStartResponse(
            session_id=body.session_id,
            message=response.message,
            buttons=response.buttons or [],
            next_step=response.next_step,
        )

    # New session
    session = ChatbotSession(session_id=body.session_id)
    db.add(session)
    await db.flush()

    return SessionStartResponse(
        session_id=body.session_id,
        message=(
            "Welcome! I'm the Venture Intelligence AI assistant — "
            "your instant window into India's PE & VC landscape.\n\n"
            "Before I pull up insights, may I know your name and work email?\n"
            "(e.g. Priya Sharma | priya@sequoia.com)"
        ),
        buttons=[],          # identity step = open text input
        next_step="identity",
    )


@router.post("/step", response_model=ChatbotStepResponse)
async def chatbot_step(
    body: ChatbotStepRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Called after every button click or text submission.
    Returns the next question + buttons, or a live data card at value_shown step,
    or an access_token when the flow completes.

    The frontend should:
      1. Display response.message as the bot's reply
      2. Show response.buttons as quick-reply chips
      3. If response.open_input = True, show a text input instead
      4. If response.insight_card is present, render the data card
      5. If response.is_final = True, store response.access_token in sessionStorage
    """
    # Load session
    session = await db.scalar(
        select(ChatbotSession).where(ChatbotSession.session_id == body.session_id)
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found. Call /session/start first.")

    if session.current_step == "converted":
        raise HTTPException(status_code=400, detail="Session already completed.")

    from app.services.chatbot_service import process_step
    response = await process_step(session, body.step, body.answer, db)

    # If conversion happened, fire CRM push in background
    if response.is_final and session.lead_id:
        lead = await db.get(Lead, session.lead_id)
        if lead:
            import asyncio
            asyncio.create_task(_push_to_crm(lead))

    return response


@router.get("/session/{session_id}")
async def get_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Returns current session state. Useful for debugging and admin review."""
    session = await db.scalar(
        select(ChatbotSession).where(ChatbotSession.session_id == session_id)
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": session.session_id,
        "current_step": session.current_step,
        "name": session.name,
        "email": session.email,
        "role": session.role,
        "use_case": session.use_case,
        "sector": session.sector,
        "deal_size": session.deal_size,
        "open_criteria": session.open_criteria,
        "converted": session.converted,
        "conversion_action": session.conversion_action,
        "sample_data_shown": session.sample_data_shown,
        "lead_id": str(session.lead_id) if session.lead_id else None,
    }
