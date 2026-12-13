import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile, status

from app.core.dependencies import CurrentUserId, DatabaseSession, PaginationParams
from app.core.exceptions import ValidationError
from app.models.document import DocumentStatus as ModelDocumentStatus
from app.schemas.document import (
    DocumentListResponse,
    DocumentResponse,
    DocumentStatus,
    DocumentStatusResponse,
    ReplaceDocumentResponse,
)
from app.services.document_service import DocumentService

logger = structlog.get_logger()
router = APIRouter(prefix="/documents", tags=["documents"])


async def process_document_background(document_id: str) -> None:
    from app.db.database import get_session_context
    async with get_session_context() as session:
        doc_service = DocumentService(session)
        try:
            await doc_service.process_document(document_id)
        except Exception as e:
            logger.exception(
                "background_document_processing_failed",
                document_id=document_id,
                error=str(e),
            )
        finally:
            await doc_service.close()


@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    session: DatabaseSession,
    user_id: CurrentUserId,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
) -> DocumentResponse:
    if not file.filename:
        raise ValidationError("No file provided")

    file_content = await file.read()

    doc_service = DocumentService(session)
    try:
        document = await doc_service.upload_document(
            user_id=user_id,
            file_content=file_content,
            original_filename=file.filename,
            mime_type=file.content_type or "application/pdf",
        )
        # Commit before scheduling background work so the separate background DB session can see the row.
        await session.commit()
        await session.refresh(document)
    finally:
        await doc_service.close()

    background_tasks.add_task(process_document_background, document.id)

    return DocumentResponse.model_validate(document)


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    session: DatabaseSession,
    user_id: CurrentUserId,
    pagination: PaginationParams,
    search: str | None = None,
    status: DocumentStatus | None = None,
) -> DocumentListResponse:
    page, page_size = pagination
    doc_service = DocumentService(session)
    model_status = ModelDocumentStatus(status) if status else None
    documents, total = await doc_service.list_documents(
        user_id=user_id,
        page=page,
        page_size=page_size,
        search=search,
        status=model_status,
    )
    await doc_service.close()

    total_pages = (total + page_size - 1) // page_size

    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in documents],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    session: DatabaseSession,
    user_id: CurrentUserId,
    document_id: str,
) -> DocumentResponse:
    doc_service = DocumentService(session)
    document = await doc_service.get_document(document_id, user_id)
    await doc_service.close()
    return DocumentResponse.model_validate(document)


@router.get("/{document_id}/status", response_model=DocumentStatusResponse)
async def get_document_status(
    session: DatabaseSession,
    user_id: CurrentUserId,
    document_id: str,
) -> DocumentStatusResponse:
    doc_service = DocumentService(session)
    document = await doc_service.get_document_status(document_id, user_id)
    await doc_service.close()
    return DocumentStatusResponse.model_validate(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    session: DatabaseSession,
    user_id: CurrentUserId,
    document_id: str,
) -> None:
    doc_service = DocumentService(session)
    await doc_service.delete_document(document_id, user_id)
    await doc_service.close()


@router.post("/{document_id}/replace", response_model=ReplaceDocumentResponse, status_code=status.HTTP_201_CREATED)
async def replace_document(
    session: DatabaseSession,
    user_id: CurrentUserId,
    background_tasks: BackgroundTasks,
    document_id: str,
    file: UploadFile = File(...),
) -> ReplaceDocumentResponse:
    if not file.filename:
        raise ValidationError("No file provided")

    file_content = await file.read()

    doc_service = DocumentService(session)
    try:
        new_document = await doc_service.replace_document(
            document_id=document_id,
            user_id=user_id,
            file_content=file_content,
            original_filename=file.filename,
            mime_type=file.content_type or "application/pdf",
        )
        await session.commit()
    finally:
        await doc_service.close()

    async def activate_after_processing() -> None:
        from app.db.database import get_session_context
        async with get_session_context() as bg_session:
            bg_doc_service = DocumentService(bg_session)
            try:
                await bg_doc_service.process_document(new_document.id)
                await bg_doc_service.activate_new_version(new_document.id, user_id)
            except Exception as e:
                logger.exception(
                    "background_document_replacement_failed",
                    document_id=new_document.id,
                    error=str(e),
                )
            finally:
                await bg_doc_service.close()

    background_tasks.add_task(activate_after_processing)

    return ReplaceDocumentResponse(
        new_document_id=new_document.id,
        message="Document replacement initiated. New version will be activated after processing.",
    )
