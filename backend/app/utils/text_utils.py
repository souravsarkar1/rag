import re
from collections.abc import Generator


def estimate_token_count(text: str) -> int:
    return max(1, len(text) // 4)


def split_into_sentences(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [s.strip() for s in sentences if s.strip()]


def chunk_text_by_tokens(
    text: str,
    chunk_size: int,
    overlap: int,
    page_start: int,
    page_end: int,
) -> Generator[dict, None, None]:
    sentences = split_into_sentences(text)
    if not sentences:
        return

    current_chunk: list[str] = []
    current_tokens = 0
    chunk_index = 0

    for sentence in sentences:
        sentence_tokens = estimate_token_count(sentence)

        if current_tokens + sentence_tokens > chunk_size and current_chunk:
            chunk_text = " ".join(current_chunk)
            yield {
                "chunk_index": chunk_index,
                "content": chunk_text,
                "token_count": current_tokens,
                "page_start": page_start,
                "page_end": page_end,
            }
            chunk_index += 1

            overlap_tokens = 0
            overlap_sentences: list[str] = []
            for s in reversed(current_chunk):
                s_tokens = estimate_token_count(s)
                if overlap_tokens + s_tokens <= overlap:
                    overlap_sentences.insert(0, s)
                    overlap_tokens += s_tokens
                else:
                    break

            current_chunk = overlap_sentences
            current_tokens = overlap_tokens

        current_chunk.append(sentence)
        current_tokens += sentence_tokens

    if current_chunk:
        chunk_text = " ".join(current_chunk)
        yield {
            "chunk_index": chunk_index,
            "content": chunk_text,
            "token_count": current_tokens,
            "page_start": page_start,
            "page_end": page_end,
        }


def chunk_pages(
    pages: list[dict],
    chunk_size: int,
    overlap: int,
) -> list[dict]:
    all_chunks = []

    for page in pages:
        page_number = page["page_number"]
        text = page["text"]

        if not text.strip():
            continue

        for chunk in chunk_text_by_tokens(
            text,
            chunk_size,
            overlap,
            page_number,
            page_number,
        ):
            all_chunks.append(chunk)

    return all_chunks
