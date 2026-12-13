from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import OllamaError
from app.models.document_chunk import DocumentChunk
from app.services.ollama_service import OllamaService

settings = get_settings()


class EmbeddingService:
    def __init__(self, session: AsyncSession, ollama_service: OllamaService | None = None):
        self.session = session
        self.ollama = ollama_service or OllamaService()
        self.batch_size = 32

    async def generate_and_store_embeddings(
        self,
        document_id: str,
        user_id: str,
        chunks: list[dict],
    ) -> list[DocumentChunk]:
        stored_chunks = []
        texts = [chunk["content"] for chunk in chunks]

        for i in range(0, len(texts), self.batch_size):
            batch_texts = texts[i:i + self.batch_size]
            batch_chunks = chunks[i:i + self.batch_size]

            try:
                embeddings = await self.ollama.generate_embeddings_batch(batch_texts)
            except Exception as e:
                raise OllamaError(f"Failed to generate embeddings: {e!s}") from e

            for j, (chunk_data, embedding) in enumerate(zip(batch_chunks, embeddings)):
                chunk = DocumentChunk(
                    document_id=document_id,
                    user_id=user_id,
                    chunk_index=chunk_data["chunk_index"],
                    page_start=chunk_data["page_start"],
                    page_end=chunk_data["page_end"],
                    content=chunk_data["content"],
                    embedding=embedding,
                    token_count=chunk_data["token_count"],
                )
                self.session.add(chunk)
                stored_chunks.append(chunk)

            await self.session.flush()

        return stored_chunks

    async def delete_document_embeddings(self, document_id: str) -> int:
        result = await self.session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
        )
        return int(result.rowcount or 0)
