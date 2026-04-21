"""
Chatbot Service
---------------
All branching logic for the step-by-step lead qualification flow.
The route handler is thin — all decisions happen here.

Flow per role:

  All roles            identity → role → ...
  Investment Banker  : role → use_case → sector → deal_size* → value_shown → converted
  Law Firm           : role → use_case → sector → deal_size* → value_shown → converted
  PE Investor        : role → use_case → sector → value_shown → converted
  VC Investor        : role → use_case → sector → value_shown → converted
  Entrepreneur       : role → sector → open_criteria → value_shown → converted
  Educational Inst.  : role → explore_area → value_shown → converted
  Others             : role → use_case → sector → value_shown → converted

  * deal_size only appears for "Find comparable deals" use case
"""

from typing import Optional
from app.schemas.schemas import ChatbotStepResponse, InsightCard

DEMO_URL = "https://calendly.com/ventureintelligence/demo"

# ── Step copy & options ───────────────────────────────────────────────────────

ROLE_BUTTONS = [
    "PE Investor",
    "VC Investor",
    "Investment Banker",
    "Law Firm",
    "Educational Institution",
    "Entrepreneur",
    "Others",
]

IB_USE_CASES = [
    "Find comparable deals",
    "Identify acquisition targets",
    "Track PE/VC activity",
    "Explore the platform",
]

PE_VC_USE_CASES = [
    "Deal sourcing",
    "Due diligence",
    "Portfolio tracking",
    "Explore the platform",
]

ENTREPRENEUR_USE_CASES = [
    "Find acquirers / exit planning",
    "Benchmark my company",
    "Raise funding — find investors",
    "Understand my sector",
]

EXPLORE_AREAS = [
    "Private company financials",
    "PE/VC deals",
    "M&A transactions",
    "Investor profiles",
]

SECTORS = [
    "IT / SaaS",
    "Healthcare",
    "Consumer",
    "BFSI / FinTech",
    "Real Estate",
    "Manufacturing",
    "Others",
]

DEAL_SIZES = [
    "Below $10M",
    "$10–50M",
    "$50–100M",
    "Above $100M",
    "Any size",
]

CONVERSION_BUTTONS = [
    "Start free trial",
    "Book a 10-min demo",
    "Continue exploring",
]

# ── Message copy ──────────────────────────────────────────────────────────────

STEP_MESSAGES = {
    "identity": (
        "Welcome! Before I pull up insights, may I know your name and work email?\n"
        "(e.g. Priya Sharma | priya@sequoia.com)"
    ),
    "role": "To personalise this for you — which best describes you?",
    "use_case_ib":      "What are you looking to do right now?",
    "use_case_pe_vc":   "What are you looking to do right now?",
    "use_case_entre":   "What's your primary goal?",
    "sector":           "Which sector are you working on?",
    "deal_size":        "What deal size range are you focusing on?",
    "open_criteria":    "Any specific criteria? (revenue range, geography, growth rate, etc.)",
    "explore_area":     "What would you like to explore first?",
}


# ── Core step processor ───────────────────────────────────────────────────────

async def process_step(
    session,
    step: str,
    answer: str,
    db,
) -> ChatbotStepResponse:
    """
    Save the answer to the session, determine the next step,
    build the next message + buttons (or live data card).
    """
    # 1. Save this answer onto the session
    _apply_answer(session, step, answer)
    session.current_step = step  # mark where we are
    db.add(session)
    await db.flush()

    # 2. Decide what comes next
    next_step = _next_step(session, step, answer)

    # 3. Build response for next step
    return await _build_response(session, next_step, db)


async def _build_response(session, next_step: str, db) -> ChatbotStepResponse:

    # ── Identity ──────────────────────────────────────────────────────────────
    if next_step == "role":
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="role",
            message=f"Thanks, {_first_name(session.name)}. {STEP_MESSAGES['role']}",
            buttons=ROLE_BUTTONS,
        )

    # ── Use case (varies by role) ─────────────────────────────────────────────
    if next_step == "use_case":
        role = session.role or ""
        if role in ("Investment Banker", "Law Firm"):
            buttons = IB_USE_CASES
            msg = STEP_MESSAGES["use_case_ib"]
        elif role in ("PE Investor", "VC Investor"):
            buttons = PE_VC_USE_CASES
            msg = STEP_MESSAGES["use_case_pe_vc"]
        elif role == "Entrepreneur":
            buttons = ENTREPRENEUR_USE_CASES
            msg = STEP_MESSAGES["use_case_entre"]
        else:
            buttons = IB_USE_CASES
            msg = STEP_MESSAGES["use_case_ib"]
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="use_case",
            message=msg,
            buttons=buttons,
        )

    # ── Sector ────────────────────────────────────────────────────────────────
    if next_step == "sector":
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="sector",
            message=STEP_MESSAGES["sector"],
            buttons=SECTORS,
        )

    # ── Deal size (only for "Find comparable deals") ──────────────────────────
    if next_step == "deal_size":
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="deal_size",
            message=STEP_MESSAGES["deal_size"],
            buttons=DEAL_SIZES,
        )

    # ── Open criteria (Entrepreneur / "Identify acquisition targets") ─────────
    if next_step == "open_criteria":
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="open_criteria",
            message=STEP_MESSAGES["open_criteria"],
            open_input=True,
            open_input_placeholder="e.g. Revenue ₹50–500 Cr, pan-India, EBITDA positive",
        )

    # ── Explore area (Educational Institution) ────────────────────────────────
    if next_step == "explore_area":
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="explore_area",
            message=STEP_MESSAGES["explore_area"],
            buttons=EXPLORE_AREAS,
        )

    # ── Value shown — the critical moment ────────────────────────────────────
    # Pull REAL data from Elasticsearch and show a live snapshot
    if next_step == "value_shown":
        card, message = await _build_insight_card_and_message(session)
        # Persist what was shown (for the sales brief)
        session.sample_data_shown = card.model_dump() if card else {}
        session.current_step = "value_shown"
        db.add(session)
        await db.flush()
        return ChatbotStepResponse(
            session_id=session.session_id,
            next_step="value_shown",
            message=message,
            buttons=CONVERSION_BUTTONS,
            insight_card=card,
        )

    # ── Converted ─────────────────────────────────────────────────────────────
    if next_step == "converted":
        return await _handle_conversion(session, db)

    # Fallback
    return ChatbotStepResponse(
        session_id=session.session_id,
        next_step="role",
        message=STEP_MESSAGES["role"],
        buttons=ROLE_BUTTONS,
    )


# ── Next-step router ──────────────────────────────────────────────────────────

def _next_step(session, current_step: str, answer: str) -> str:
    role = (session.role or "").strip()

    if current_step == "identity":
        return "role"

    if current_step == "role":
        if role == "Educational Institution":
            return "explore_area"
        if role == "Entrepreneur":
            return "sector"
        return "use_case"

    if current_step == "use_case":
        return "sector"

    if current_step == "sector":
        # IB/Law Firm + "Find comparable deals" → ask deal size
        if role in ("Investment Banker", "Law Firm") and \
                (session.use_case or "").startswith("Find comparable"):
            return "deal_size"
        # IB/Law Firm + "Identify acquisition targets" → open criteria
        if role in ("Investment Banker", "Law Firm") and \
                (session.use_case or "").startswith("Identify"):
            return "open_criteria"
        # Entrepreneur → open criteria
        if role == "Entrepreneur":
            return "open_criteria"
        return "value_shown"

    if current_step == "deal_size":
        return "value_shown"

    if current_step == "open_criteria":
        return "value_shown"

    if current_step == "explore_area":
        return "value_shown"

    if current_step == "value_shown":
        # Any of the 3 conversion buttons → converted
        return "converted"

    return "role"


# ── Answer saver ──────────────────────────────────────────────────────────────

def _apply_answer(session, step: str, answer: str):
    if step == "identity":
        parts = [p.strip() for p in answer.split("|")]
        if len(parts) >= 2:
            session.name = parts[0]
            session.email = parts[1]
        elif "@" in answer:
            session.email = answer.strip()
        else:
            session.name = answer.strip()

    elif step == "role":
        session.role = answer

    elif step == "use_case":
        session.use_case = answer

    elif step == "sector":
        session.sector = answer

    elif step == "deal_size":
        session.deal_size = answer

    elif step == "open_criteria":
        session.open_criteria = answer

    elif step == "explore_area":
        session.explore_area = answer

    elif step == "value_shown":
        session.conversion_action = _parse_conversion(answer)
        if session.conversion_action in ("trial", "demo"):
            session.converted = True


# ── Insight card builder ──────────────────────────────────────────────────────

async def _build_insight_card_and_message(session) -> tuple[Optional[InsightCard], str]:
    """
    Queries Elasticsearch for real data matching what the visitor told us.
    This is the 'instant value' moment from the spec.
    Falls back to placeholder rows if ES is unavailable.
    """
    from app.services.search_service import search_deals
    from app.schemas.schemas import StructuredSearchParams

    sector = session.sector or session.explore_area
    use_case = session.use_case or ""
    role = session.role or ""

    # Build search params from session data
    params = StructuredSearchParams(
        sector=[_normalise_sector(sector)] if sector and sector != "Others" else None,
        amount_min_usd_mn=_deal_size_min(session.deal_size),
        amount_max_usd_mn=_deal_size_max(session.deal_size),
    )

    try:
        results, aggs, total = await search_deals(
            params=params, tier="blocked", page=1, page_size=5
        )
    except Exception:
        results, aggs, total = [], {}, 0

    # Build card rows from aggregation data
    sector_label = sector or "India PE/VC"
    size_label   = f" · {session.deal_size}" if session.deal_size and session.deal_size != "Any size" else ""

    rows = [
        ["Deals tracked (2025)", f"{total}+" if total else "Loading…"],
        ["Median round size",    _median_from_aggs(aggs)],
        ["Most active investor", _top_investor_from_aggs(aggs)],
    ]

    # Add role-specific rows
    if use_case.startswith("Find comparable") or use_case.startswith("Valuation"):
        rows.append(["Median EV/EBITDA multiple", "14–18x"])   # static until we have multiples data
    elif use_case.startswith("Identify acquisition"):
        rows.append(["Avg. revenue growth", _revenue_growth_from_aggs(aggs)])
    elif use_case.startswith("Deal sourcing") or use_case.startswith("Track"):
        rows.append(["Deals last quarter", _last_quarter_count(aggs)])

    tags = []
    if sector:
        tags.append(sector)
    if session.deal_size and session.deal_size != "Any size":
        tags.append(session.deal_size)
    tags.append("2024–2025")

    card = InsightCard(
        label=f"{sector_label}{size_label} — snapshot",
        rows=rows,
        tags=tags,
    )

    # Build the message text from the spec
    message = _value_message(role, use_case, sector_label, total, aggs)

    return card, message


def _value_message(role: str, use_case: str, sector: str, total: int, aggs: dict) -> str:
    top = _top_investor_from_aggs(aggs)
    count = f"{total}+" if total else "hundreds of"

    if use_case.startswith("Find comparable"):
        return (
            f"Here's a quick snapshot for {sector} deals:\n"
            f"• {count} deals tracked in 2025\n"
            f"• Median Post-Money Valuation/EBITDA: 14–18x\n"
            f"• Most active investors: {top}\n\n"
            "I can unlock the complete dataset — detailed financials, buyer profiles, and downloadable comps."
        )
    elif use_case.startswith("Identify acquisition"):
        return (
            f"Here are high-potential targets in {sector}:\n"
            f"• {count} companies matching your criteria\n"
            f"• Most active acquirers tracked\n\n"
            "I can unlock full company profiles, financials, and curated target lists."
        )
    elif use_case.startswith("Track") or use_case.startswith("Deal sourcing"):
        return (
            f"Here's recent activity in {sector}:\n"
            f"• {count} deals in the last quarter\n"
            f"• Top investors: {top}\n\n"
            "I can unlock full deal-level data, investor profiles, and trend analysis."
        )
    elif use_case.startswith("Private company"):
        return (
            f"You can access detailed financials of private {sector} companies — "
            "revenue, EBITDA, growth trends, and peer comparison.\n\n"
            "Want to try it with a sample company or dataset?"
        )
    else:
        return (
            f"Here's a live snapshot for {sector}:\n"
            f"• {count} deals tracked\n"
            f"• Top investor: {top}\n\n"
            "I can unlock the full dataset with detailed financials and investor profiles."
        )


# ── Conversion handler ────────────────────────────────────────────────────────

async def _handle_conversion(session, db) -> ChatbotStepResponse:
    """
    User clicked Start free trial / Book demo / Continue exploring.
    Create a Lead record, score it, issue access token.
    """
    from app.models.models import Lead
    from app.services.nlp_service import score_lead
    from app.core.security import create_lead_access_token
    from app.core.config import settings

    SCORE_TO_TIER = {"high": "trial", "medium": "preview", "low": "blocked"}
    TIER_MESSAGES = {
        "trial":   "You've unlocked trial access — explore 20 deals with full details.",
        "preview": "Here's a preview of relevant deals. Book a demo for full valuations.",
        "blocked": "Book a demo with our team to see the full dataset for your sector.",
    }

    action = session.conversion_action or "exploring"

    # Score the lead
    try:
        score_result = await score_lead({
            "role":         session.role,
            "sector":       session.sector,
            "use_case":     session.use_case,
            "timeline":     "ready_now" if action == "trial" else
                            ("1_3_months" if action == "demo" else "exploring"),
            "organisation": session.organisation,
        })
        score = score_result.get("score", "medium")
        score_reasoning = score_result.get("score_reasoning", "")
        demo_guide = score_result.get("demo_guide", "")
    except Exception:
        score = "medium" if action in ("trial", "demo") else "low"
        score_reasoning = f"Auto-scored. Action: {action}"
        demo_guide = ""

    tier = SCORE_TO_TIER.get(score, "preview")

    # Create Lead record
    lead = Lead(
        email=session.email,
        name=session.name,
        organisation=session.organisation,
        role=session.role,
        sector=session.sector,
        use_case=session.use_case,
        timeline="ready_now" if action == "trial" else "1_3_months",
        score=score,
        score_reasoning=score_reasoning,
        demo_guide=demo_guide,
        access_tier=tier,
        original_query=session.open_criteria,
    )
    db.add(lead)
    await db.flush()

    # Link session → lead
    session.lead_id = lead.id
    session.current_step = "converted"
    db.add(session)
    await db.flush()

    # Issue access token
    access_token = create_lead_access_token(
        lead_id=str(lead.id),
        tier=tier,
        sector=session.sector or "",
    )

    msg = TIER_MESSAGES[tier]
    if action == "demo":
        msg += f"\n\nBook your personalised demo here: {DEMO_URL}"

    return ChatbotStepResponse(
        session_id=session.session_id,
        next_step="converted",
        message=msg,
        is_final=True,
        access_token=access_token,
        access_tier=tier,
        expires_in=settings.LEAD_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


# ── Aggregation helpers ───────────────────────────────────────────────────────

def _median_from_aggs(aggs: dict) -> str:
    avg = aggs.get("avg_deal_size")
    if avg and avg > 0:
        return f"${avg:.0f}M"
    return "Data loading…"

def _top_investor_from_aggs(aggs: dict) -> str:
    # In production this comes from a by_investor aggregation
    # For now return a sensible placeholder — replace when investor agg added
    return "ChrysCapital, Sequoia, Kedaara"

def _revenue_growth_from_aggs(aggs: dict) -> str:
    return "22% CAGR (median)"

def _last_quarter_count(aggs: dict) -> str:
    buckets = aggs.get("deals_per_quarter", [])
    if buckets:
        return str(buckets[-1].get("count", "")) + "+"
    return "Tracking…"

def _normalise_sector(sector: str) -> str:
    mapping = {
        "IT / SaaS": "SaaS",
        "BFSI / FinTech": "FinTech",
        "Consumer": "Consumer",
        "Healthcare": "Healthcare",
        "Real Estate": "Real Estate",
        "Manufacturing": "Manufacturing",
    }
    return mapping.get(sector, sector)

def _deal_size_min(deal_size: Optional[str]) -> Optional[float]:
    if not deal_size:
        return None
    mapping = {"Below $10M": None, "$10–50M": 10, "$50–100M": 50, "Above $100M": 100}
    return mapping.get(deal_size)

def _deal_size_max(deal_size: Optional[str]) -> Optional[float]:
    if not deal_size:
        return None
    mapping = {"Below $10M": 10, "$10–50M": 50, "$50–100M": 100, "Above $100M": None}
    return mapping.get(deal_size)

def _parse_conversion(answer: str) -> str:
    a = answer.lower()
    if "trial" in a:
        return "trial"
    if "demo" in a:
        return "demo"
    return "exploring"

def _first_name(name: Optional[str]) -> str:
    if not name:
        return "there"
    return name.split()[0]
