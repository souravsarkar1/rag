from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class DocumentResponse(BaseModel):
    id: str
    original_filename: str
    file_size: int
    mime_type: str
    total_pages: int
    status: DocumentStatus
    processing_error: str | None = None
    version_number: int
    is_active_version: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentListResponse(BaseModel):
    documents: list[DocumentResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class DocumentStatusResponse(BaseModel):
    id: str
    status: DocumentStatus
    processing_error: str | None = None
    total_pages: int
    version_number: int

    model_config = ConfigDict(from_attributes=True)


class ReplaceDocumentResponse(BaseModel):
    new_document_id: str
    message: str
