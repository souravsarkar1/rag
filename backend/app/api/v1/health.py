from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import get_settings
from app.core.dependencies import DatabaseSession
from app.services.ollama_service import OllamaService

settings = get_settings()

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def health_check() -> dict:
    return {
        "status": "healthy",
        "service": settings.app_name,
        "version": "0.1.0",
    }


@router.get("/db")
async def database_health(session: DatabaseSession) -> dict:
    try:
        await session.execute(text("SELECT 1"))
        return {"status": "healthy", "database": "connected"}
    except Exception as e:
        return {"status": "unhealthy", "database": "disconnected", "error": str(e)}


@router.get("/ollama")
async def ollama_health() -> dict:
    ollama = OllamaService()
    try:
        healthy = await ollama.health_check()
        if healthy:
            models_available = await ollama.check_model_availability()
            return {
                "status": "healthy" if models_available else "degraded",
                "ollama": "connected",
                "model_available": models_available,
                "model": settings.ollama_llm_model,
            }
        return {"status": "unhealthy", "ollama": "disconnected"}
    except Exception as e:
        return {"status": "unhealthy", "ollama": "error", "error": str(e)}
    finally:
        await ollama.close()


@router.get("/ready")
async def readiness_check(
    session: DatabaseSession,
) -> dict:
    db_healthy = False
    ollama_healthy = False

    try:
        await session.execute(text("SELECT 1"))
        db_healthy = True
    except Exception:
        pass

    ollama = OllamaService()
    try:
        ollama_healthy = await ollama.health_check()
    except Exception:
        pass
    finally:
        await ollama.close()

    ready = db_healthy and ollama_healthy

    return {
        "ready": ready,
        "database": "healthy" if db_healthy else "unhealthy",
        "ollama": "healthy" if ollama_healthy else "unhealthy",
    }
