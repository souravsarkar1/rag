import socket

import structlog
from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.exc import IntegrityError, OperationalError

logger = structlog.get_logger()


class AppException(Exception):
    def __init__(
        self,
        message: str,
        error_code: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        details: dict | None = None,
    ):
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class NotFoundError(AppException):
    def __init__(self, message: str = "Resource not found", details: dict | None = None):
        super().__init__(message, "NOT_FOUND", status.HTTP_404_NOT_FOUND, details)


class UnauthorizedError(AppException):
    def __init__(self, message: str = "Unauthorized", details: dict | None = None):
        super().__init__(message, "UNAUTHORIZED", status.HTTP_401_UNAUTHORIZED, details)


class ForbiddenError(AppException):
    def __init__(self, message: str = "Forbidden", details: dict | None = None):
        super().__init__(message, "FORBIDDEN", status.HTTP_403_FORBIDDEN, details)


class ValidationError(AppException):
    def __init__(self, message: str = "Validation failed", details: dict | None = None):
        super().__init__(message, "VALIDATION_ERROR", status.HTTP_422_UNPROCESSABLE_ENTITY, details)


class ConflictError(AppException):
    def __init__(self, message: str = "Resource conflict", details: dict | None = None):
        super().__init__(message, "CONFLICT", status.HTTP_409_CONFLICT, details)


class DocumentProcessingError(AppException):
    def __init__(self, message: str = "Document processing failed", details: dict | None = None):
        super().__init__(message, "DOCUMENT_PROCESSING_FAILED", status.HTTP_500_INTERNAL_SERVER_ERROR, details)


class OllamaError(AppException):
    def __init__(self, message: str = "Ollama service error", details: dict | None = None):
        super().__init__(message, "OLLAMA_ERROR", status.HTTP_503_SERVICE_UNAVAILABLE, details)


async def app_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppException):
        return await generic_exception_handler(request, exc)
    logger.warning(
        "application_exception",
        error_code=exc.error_code,
        message=exc.message,
        details=exc.details,
        path=request.url.path,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "message": exc.message,
            "error_code": exc.error_code,
            "details": exc.details,
        },
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, HTTPException):
        return await generic_exception_handler(request, exc)
    logger.warning(
        "http_exception",
        status_code=exc.status_code,
        detail=exc.detail,
        path=request.url.path,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "message": exc.detail if isinstance(exc.detail, str) else "HTTP error",
            "error_code": f"HTTP_{exc.status_code}",
        },
    )


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, PydanticValidationError):
        return await generic_exception_handler(request, exc)
    logger.warning(
        "validation_exception",
        errors=exc.errors(),
        path=request.url.path,
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "success": False,
            "message": "Validation failed",
            "error_code": "VALIDATION_ERROR",
            "details": exc.errors(),
        },
    )


async def integrity_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, IntegrityError):
        return await generic_exception_handler(request, exc)
    logger.error(
        "integrity_exception",
        error=str(exc),
        path=request.url.path,
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "success": False,
            "message": "Resource already exists or constraint violation",
            "error_code": "CONFLICT",
        },
    )


async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, (OperationalError, OSError, socket.gaierror)) or isinstance(
        getattr(exc, "__cause__", None), (OSError, socket.gaierror)
    ):
        logger.error(
            "database_connection_error",
            error=str(exc),
            path=request.url.path,
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "success": False,
                "message": "Database connection failed. Check your internet/DNS connection or DATABASE_URL.",
                "error_code": "DATABASE_UNAVAILABLE",
            },
        )
    logger.exception(
        "unhandled_exception",
        error=str(exc),
        path=request.url.path,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "message": "Internal server error",
            "error_code": "INTERNAL_ERROR",
        },
    )
