import contextlib
import logging
import sys
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Compatibility safeguard for psycopg async on Windows
if sys.platform == "win32":
    import asyncio
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        with contextlib.suppress(AttributeError):
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from app.api.auth import router as auth_router
from app.api.history import router as history_router
from app.api.music import router as music_router
from app.api.playlists import router as playlists_router
from app.api.recommendations import router as recommendations_router
from app.api.services import router as services_router
from app.api.trims import router as trims_router
from app.api.uploads import router as uploads_router
from app.config import settings
from app.database import close_db

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http_client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
    try:
        yield
    finally:
        await app.state.http_client.aclose()
        await close_db()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS if not settings.DEBUG else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes
app.include_router(auth_router)
app.include_router(history_router)
app.include_router(music_router)
app.include_router(playlists_router)
app.include_router(recommendations_router)
app.include_router(services_router)
app.include_router(trims_router)
app.include_router(uploads_router)


@app.get("/health", tags=["system"])
async def health_check():
    return {"status": "ok", "project": settings.PROJECT_NAME, "version": settings.VERSION}
