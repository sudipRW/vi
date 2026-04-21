"""
Venture Intelligence — Phase 1 Backend
Lead capture loop: NLP search → Chatbot → Scored lead → Tiered data access → Demo
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from app.core.config import settings
from app.middleware.logging import LoggingMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.api.v1.routes import auth, deals, nlp, search, leads, analytics, admin

@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.db.session import get_engine
    from app.db.redis import redis_client
    get_engine()
    print("✅ Database connections established")
    print("✅ Redis connection established")
    yield
    from app.db.session import _engine
    if _engine:
        await _engine.dispose()
    await redis_client.aclose()
    print("🛑 Connections closed")

app = FastAPI(
    title="Venture Intelligence API — Phase 1",
    description="Lead capture loop: NLP search → Chatbot → Tiered access",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(CORSMiddleware, allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(LoggingMiddleware)
app.add_middleware(RateLimitMiddleware)

PREFIX = "/api/v1"
app.include_router(auth.router,      prefix=f"{PREFIX}/auth",      tags=["Auth"])
app.include_router(deals.router,     prefix=f"{PREFIX}/deals",     tags=["Deals"])
app.include_router(nlp.router,       prefix=f"{PREFIX}/nlp",       tags=["NLP Search"])
app.include_router(search.router,    prefix=f"{PREFIX}/search",    tags=["Search"])
app.include_router(leads.router,     prefix=f"{PREFIX}/leads",     tags=["Leads & Chatbot"])
app.include_router(analytics.router, prefix=f"{PREFIX}/analytics", tags=["Analytics"])
app.include_router(admin.router,     prefix=f"{PREFIX}/admin",     tags=["Admin"])

@app.get("/health", tags=["Health"])
async def health():
    return {"status": "ok", "phase": 1, "version": "1.0.0"}
