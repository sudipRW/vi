"""Structured search — for enterprise API consumers who build their own query objects."""
from typing import Optional
from fastapi import APIRouter, Header
from app.core.security import resolve_access_tier
from app.schemas.schemas import SearchRequest, SearchResponse
from app.services import search_service
from app.core.config import TIER_CONFIG

router = APIRouter()


@router.post("", response_model=SearchResponse)
async def structured_search(
    body: SearchRequest,
    authorization: Optional[str] = Header(None),
):
    tier, user_id = resolve_access_tier(authorization)
    results, aggs, total = await search_service.search_deals(
        params=body.params,
        tier=tier,
        page=body.page,
        page_size=body.page_size,
    )
    is_gated = tier != "full"
    return SearchResponse(
        total=total,
        page=body.page,
        page_size=body.page_size,
        tier=tier,
        results=results,
        aggregations=aggs,
        is_gated=is_gated,
        gate_message="Book a demo to unlock full access." if is_gated else None,
    )
