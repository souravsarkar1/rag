import asyncio
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import DocumentProcessingError, NotFoundError, ValidationError
from app.models.document import Document, DocumentStatus
from app.services.chunking_service import ChunkingService
from app.services.embedding_service import EmbeddingService
from app.services.ollama_service import OllamaService
from app.services.pdf_service import PDFService
from app.utils.file_utils import (
    cleanup_failed_upload,
    compute_content_hash,
    delete_file,
    generate_unique_filename,
    get_file_size,
    save_upload_file,
    validate_pdf_signature,
)

settings = get_settings()


class DocumentService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.pdf_service = PDFService()
        self.chunking_service = ChunkingService()
        self.ollama = OllamaService()
        self.embedding_service = EmbeddingService(session, self.ollama)

    async def upload_document(
        self,
        user_id: str,
        file_content: bytes,
        original_filename: str,
        mime_type: str,
    ) -> Document:
        if not original_filename.lower().endswith(".pdf"):
            raise ValidationError("Only PDF files are allowed")

        if mime_type != "application/pdf":
            raise ValidationError("Invalid MIME type. Only application/pdf is allowed")

        if len(file_content) > settings.max_upload_size_bytes:
            raise ValidationError(f"File size exceeds {settings.max_upload_size_mb}MB limit")

        stored_filename = generate_unique_filename(original_filename)
        file_path = save_upload_file(file_content, stored_filename)

        try:
            if not validate_pdf_signature(file_path):
                cleanup_failed_upload(file_path)
                raise ValidationError("Invalid PDF file signature")

            content_hash = compute_content_hash(file_path)
            file_size = get_file_size(file_path)

            existing = await self.session.execute(
                select(Document).where(
                    Document.user_id == user_id,
                    Document.content_hash == content_hash,
                    Document.is_active_version == True,
                )
            )
            if existing.scalar_one_or_none():
                cleanup_failed_upload(file_path)
                raise ValidationError("This document has already been uploaded")

            document = Document(
                user_id=user_id,
                original_filename=original_filename,
                stored_filename=stored_filename,
                file_path=str(file_path),
                file_size=file_size,
                mime_type=mime_type,
                total_pages=0,
                status=DocumentStatus.PENDING,
                content_hash=content_hash,
                version_number=1,
                is_active_version=True,
            )
            self.session.add(document)
            await self.session.flush()

            return document

        except Exception:
            cleanup_failed_upload(file_path)
            raise

    async def process_document(self, document_id: str) -> None:
        result = await self.session.execute(
            select(Document).where(Document.id == document_id)
        )
        document = result.scalar_one_or_none()

        if not document:
            raise NotFoundError("Document not found")

        document.status = DocumentStatus.PROCESSING
        await self.session.commit()

        try:
            pages = await asyncio.to_thread(
                self.pdf_service.extract_text,
                Path(document.file_path),
            )
            document.total_pages = len(pages)

            chunks = self.chunking_service.create_chunks(pages)

            if not chunks:
                raise DocumentProcessingError(
                    "No extractable text found in PDF. The file may be blank or unreadable."
                )

            await self.embedding_service.generate_and_store_embeddings(
                document_id=document.id,
                user_id=document.user_id,
                chunks=chunks,
            )

            document.status = DocumentStatus.PROCESSED
            document.processing_error = None
            await self.session.commit()

        except Exception as e:
            await self.session.rollback()
            refreshed = await self.session.execute(
                select(Document).where(Document.id == document_id)
            )
            failed_doc = refreshed.scalar_one_or_none()
            if failed_doc:
                failed_doc.status = DocumentStatus.FAILED
                failed_doc.processing_error = str(e)
                await self.session.commit()
            raise DocumentProcessingError(f"Document processing failed: {e!s}") from e

    async def get_document(self, document_id: str, user_id: str) -> Document:
        result = await self.session.execute(
            select(Document).where(
                Document.id == document_id,
                Document.user_id == user_id,
            )
        )
        document = result.scalar_one_or_none()
        if not document:
            raise NotFoundError("Document not found")
        return document

    async def list_documents(
        self,
        user_id: str,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        status: DocumentStatus | None = None,
    ) -> tuple[list[Document], int]:
        stmt = (
            select(Document, func.count(Document.id).over().label("total_count"))
            .where(Document.user_id == user_id)
        )

        if search:
            stmt = stmt.where(Document.original_filename.ilike(f"%{search}%"))

        if status:
            stmt = stmt.where(Document.status == status)

        stmt = (
            stmt.order_by(Document.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).all()
        if not rows:
            return [], 0

        documents = [row.Document for row in rows]
        total = int(rows[0].total_count or 0)
        return documents, total

    async def delete_document(self, document_id: str, user_id: str) -> bool:
        document = await self.get_document(document_id, user_id)

        await self.embedding_service.delete_document_embeddings(document_id)

        file_deleted = delete_file(document.file_path)

        await self.session.delete(document)
        await self.session.flush()

        if not file_deleted:
            pass

        return True

    async def get_document_status(self, document_id: str, user_id: str) -> Document:
        return await self.get_document(document_id, user_id)

    async def replace_document(
        self,
        document_id: str,
        user_id: str,
        file_content: bytes,
        original_filename: str,
        mime_type: str,
    ) -> Document:
        old_document = await self.get_document(document_id, user_id)

        if not original_filename.lower().endswith(".pdf"):
            raise ValidationError("Only PDF files are allowed")

        if mime_type != "application/pdf":
            raise ValidationError("Invalid MIME type. Only application/pdf is allowed")

        if len(file_content) > settings.max_upload_size_bytes:
            raise ValidationError(f"File size exceeds {settings.max_upload_size_mb}MB limit")

        stored_filename = generate_unique_filename(original_filename)
        file_path = save_upload_file(file_content, stored_filename)

        try:
            if not validate_pdf_signature(file_path):
                cleanup_failed_upload(file_path)
                raise ValidationError("Invalid PDF file signature")

            content_hash = compute_content_hash(file_path)
            file_size = get_file_size(file_path)

            new_version = Document(
                user_id=user_id,
                original_filename=original_filename,
                stored_filename=stored_filename,
                file_path=str(file_path),
                file_size=file_size,
                mime_type=mime_type,
                total_pages=0,
                status=DocumentStatus.PENDING,
                content_hash=content_hash,
                version_number=old_document.version_number + 1,
                replaces_document_id=old_document.id,
                is_active_version=False,
            )
            self.session.add(new_version)
            await self.session.flush()

            return new_version

        except Exception:
            cleanup_failed_upload(file_path)
            raise

    async def activate_new_version(self, new_document_id: str, user_id: str) -> None:
        result = await self.session.execute(
            select(Document).where(
                Document.id == new_document_id,
                Document.user_id == user_id,
            )
        )
        new_doc = result.scalar_one_or_none()
        if not new_doc:
            raise NotFoundError("New document version not found")

        if new_doc.replaces_document_id:
            old_result = await self.session.execute(
                select(Document).where(Document.id == new_doc.replaces_document_id)
            )
            old_doc = old_result.scalar_one_or_none()
            if old_doc:
                old_doc.is_active_version = False

        new_doc.is_active_version = True
        await self.session.flush()

    async def close(self) -> None:
        await self.ollama.close()
