from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.config import get_settings
from app.models.document import Document, DocumentStatus
from app.models.document_chunk import DocumentChunk
from app.services.ollama_service import OllamaService

settings = get_settings()


class VectorService:
    def __init__(
        self,
        session: AsyncSession,
        ollama_service: OllamaService | None = None,
    ):
        self.session = session
        self.ollama = ollama_service or OllamaService()
        self.top_k = settings.retrieval_top_k
        self.similarity_threshold = settings.similarity_threshold

    async def get_processed_documents(self, user_id: str) -> list[dict]:
        stmt = (
            select(Document.id, Document.original_filename, Document.total_pages)
            .where(
                Document.user_id == user_id,
                Document.is_active_version == True,
                Document.status == DocumentStatus.PROCESSED,
            )
            .order_by(Document.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return [
            {
                "id": row.id,
                "original_filename": row.original_filename,
                "total_pages": row.total_pages,
            }
            for row in result.all()
        ]

    async def get_overview_chunks(
        self,
        user_id: str,
        limit: int = 16,
    ) -> list[dict]:
        stmt = (
            select(DocumentChunk, Document.original_filename)
            .options(
                load_only(
                    DocumentChunk.id,
                    DocumentChunk.document_id,
                    DocumentChunk.chunk_index,
                    DocumentChunk.page_start,
                    DocumentChunk.page_end,
                    DocumentChunk.content,
                )
            )
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.user_id == user_id,
                Document.user_id == user_id,
                Document.is_active_version == True,
                Document.status == DocumentStatus.PROCESSED,
            )
            .order_by(Document.created_at.desc(), DocumentChunk.chunk_index.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return [
            {
                "chunk": row.DocumentChunk,
                "document_name": row.original_filename,
                "similarity": 1.0,
            }
            for row in result.all()
        ]

    async def search(
        self,
        query: str,
        user_id: str,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
    ) -> list[dict]:
        top_k = top_k or self.top_k
        similarity_threshold = (
            self.similarity_threshold if similarity_threshold is None else similarity_threshold
        )

        query_embedding = await self.ollama.generate_embedding(query)
        distance = DocumentChunk.embedding.cosine_distance(query_embedding)
        similarity = (1 - distance).label("similarity")

        base_stmt = (
            select(
                DocumentChunk,
                Document.original_filename,
                similarity,
            )
            .options(
                load_only(
                    DocumentChunk.id,
                    DocumentChunk.document_id,
                    DocumentChunk.chunk_index,
                    DocumentChunk.page_start,
                    DocumentChunk.page_end,
                    DocumentChunk.content,
                )
            )
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.user_id == user_id,
                Document.user_id == user_id,
                Document.is_active_version == True,
                Document.status == DocumentStatus.PROCESSED,
            )
        )

        result = await self.session.execute(
            base_stmt.where((1 - distance) >= similarity_threshold)
            .order_by(distance)
            .limit(top_k)
        )
        rows = result.all()

        # If strict threshold found nothing, retry with relaxed floor so valid phrasings still match.
        if not rows and similarity_threshold > 0.18:
            relaxed = await self.session.execute(
                base_stmt.where((1 - distance) >= 0.18)
                .order_by(distance)
                .limit(top_k)
            )
            rows = relaxed.all()

        return [
            {
                "chunk": row.DocumentChunk,
                "document_name": row.original_filename,
                "similarity": float(row.similarity),
            }
            for row in rows
        ]

    async def get_chunk_by_id(self, chunk_id: str, user_id: str) -> DocumentChunk | None:
        from sqlalchemy import select
        stmt = select(DocumentChunk).where(
            DocumentChunk.id == chunk_id,
            DocumentChunk.user_id == user_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
