import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.exceptions import (
    AppException,
    app_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    integrity_exception_handler,
    validation_exception_handler,
)
from app.db.database import close_db, init_db
from app.services.ollama_service import OllamaService

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    warmup_task = asyncio.create_task(OllamaService().warmup())
    yield
    if not warmup_task.done():
        warmup_task.cancel()
    await OllamaService.close_all()
    await close_db()


app = FastAPI(
    title=settings.app_name,
    description="ViralLens - AI-powered document intelligence API",
    version="0.1.0",
    lifespan=lifespan,
    default_response_class=ORJSONResponse,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(ValidationError, validation_exception_handler)
app.add_exception_handler(IntegrityError, integrity_exception_handler)

app.include_router(api_router)


@app.get("/")
async def root() -> dict:
    return {
        "message": "Welcome to ViralLens API",
        "version": "0.1.0",
        "docs": "/docs",
    }
