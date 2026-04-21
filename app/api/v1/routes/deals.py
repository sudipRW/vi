"""Deals — serve deal data respecting access tier."""
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.security import resolve_access_tier, get_current_user_id
from app.db.session import get_db
from app.models.models import Deal

router = APIRouter()


@router.get("/{deal_id}")
async def get_deal(
    deal_id: UUID,
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    Single deal. Fields masked based on access tier.
    Subscribers see everything. Trial leads see full. Preview leads see no amounts.
    Blocked/anon see company name hidden.
    """
    deal = await db.scalar(
        select(Deal).options(selectinload(Deal.company)).where(Deal.id == deal_id)
    )
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found")

    tier, _ = resolve_access_tier(authorization)

    return _serialize_deal(deal, tier)


@router.get("")
async def list_deals(
    page: int = 1,
    page_size: int = 20,
    sector: Optional[str] = None,
    deal_type: Optional[str] = None,
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    tier, _ = resolve_access_tier(authorization)

    from app.core.config import TIER_CONFIG
    max_r = TIER_CONFIG[tier]["max_results"]
    real_page_size = min(page_size, max_r)

    q = select(Deal).options(selectinload(Deal.company)).order_by(Deal.deal_date.desc())
    if sector:
        q = q.where(Deal.sector == sector)
    if deal_type:
        q = q.where(Deal.deal_type == deal_type)

    result = await db.execute(q.offset((page - 1) * real_page_size).limit(real_page_size))
    deals = result.scalars().all()

    return {
        "tier": tier,
        "page": page,
        "page_size": real_page_size,
        "results": [_serialize_deal(d, tier) for d in deals],
    }


# Editorial create — only for authenticated VI staff
@router.post("", status_code=201)
async def create_deal(
    body: dict,
    caller: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    deal = Deal(**body)
    db.add(deal)
    await db.flush()
    return {"id": str(deal.id), "status": "created"}


def _serialize_deal(deal: Deal, tier: str) -> dict:
    from app.core.config import TIER_CONFIG
    cfg = TIER_CONFIG[tier]

    company_name = (
        deal.company.name if deal.company else ""
    ) if cfg["show_name"] else "*** Subscribe to view"

    return {
        "id": str(deal.id),
        "deal_type": deal.deal_type,
        "deal_stage": deal.deal_stage,
        "deal_date": deal.deal_date.isoformat() if deal.deal_date else None,
        "sector": deal.sector,
        "geography": deal.geography,
        "company_name": company_name,
        "amount_usd_mn": deal.amount_usd_mn if cfg["show_amount"] else None,
        "valuation_usd_mn": deal.valuation_usd_mn if cfg["show_amount"] else None,
        "editorial_verified": deal.editorial_verified,
        "tier": tier,
        "blurred": not cfg["show_name"] or not cfg["show_amount"],
    }
