"""
NLP Search — the primary search endpoint.
Accepts a natural language query + Authorization header.
Decodes the token to determine access tier, then executes search with the right ceiling.
"""
from typing import Optional
from fastapi import APIRouter, Header
from app.core.config import TIER_CONFIG
from app.core.security import resolve_access_tier
from app.schemas.schemas import NLPQueryRequest, NLPParseResponse, SearchResponse
from app.services import nlp_service, search_service

router = APIRouter()


@router.post("/parse", response_model=NLPParseResponse)
async def parse_query(body: NLPQueryRequest):
    """
    Step 1 of search: parse natural language → structured params.
    No auth required — used by the frontend to show the chatbot after parsing.
    """
    params, entities, confidence = await nlp_service.parse_nlp_query(body.query)
    return NLPParseResponse(
        raw_query=body.query,
        structured_params=params,
        entities_detected=entities,
        confidence=confidence,
    )


@router.post("/search", response_model=SearchResponse)
async def nlp_search(
    body: NLPQueryRequest,
    page: int = 1,
    page_size: int = 20,
    authorization: Optional[str] = Header(None),
):
    """
    End-to-end NLP search.
    1. Resolve access tier from token (lead token OR subscriber JWT OR none)
    2. Parse query
    3. Execute search with tier-based ceiling
    4. Return results with gate message if applicable

    Token types accepted in Authorization header:
      - No token          → tier = "blocked"  (5 blurred results)
      - Lead access token → tier from chatbot score (trial/preview/blocked)
      - Subscriber JWT    → tier = "full"     (unlimited)
    """
    tier, user_id = resolve_access_tier(authorization)

    params, entities, confidence = await nlp_service.parse_nlp_query(body.query)

    results, aggs, total = await search_service.search_deals(
        params=params,
        tier=tier,
        page=page,
        page_size=page_size,
    )

    cfg = TIER_CONFIG[tier]
    is_gated = tier != "full"
    gate_message = _gate_message(tier) if is_gated else None

    return SearchResponse(
        total=total,
        page=page,
        page_size=page_size,
        tier=tier,
        results=results,
        aggregations=aggs,
        is_gated=is_gated,
        gate_message=gate_message,
    )


def _gate_message(tier: str) -> str:
    return {
        "trial":   "You're on trial access. Book a demo to unlock unlimited deals, full financials, and investor data.",
        "preview": "Amounts and valuations are hidden on your plan. Book a demo to unlock full data.",
        "blocked": "Complete the quick questionnaire to see relevant deals for your sector.",
    }.get(tier, "")
