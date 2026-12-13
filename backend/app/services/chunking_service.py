from app.core.config import get_settings
from app.utils.text_utils import chunk_pages

settings = get_settings()


class ChunkingService:
    def __init__(
        self,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ):
        self.chunk_size = chunk_size or settings.chunk_size
        self.chunk_overlap = chunk_overlap or settings.chunk_overlap

    def create_chunks(self, pages: list[dict]) -> list[dict]:
        return chunk_pages(pages, self.chunk_size, self.chunk_overlap)
