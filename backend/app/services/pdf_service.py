from functools import lru_cache
from pathlib import Path

import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

from app.core.exceptions import DocumentProcessingError


@lru_cache(maxsize=1)
def _get_ocr_engine() -> RapidOCR:
    return RapidOCR(use_angle_cls=False)


class PDFService:
    @staticmethod
    def _extract_page_ocr(page: pymupdf.Page) -> str:
        pix = page.get_pixmap(dpi=120)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n == 4:
            img = img[:, :, :3]
        elif pix.n == 1:
            img = np.repeat(img, 3, axis=2)

        ocr = _get_ocr_engine()
        result, _ = ocr(img)
        if not result:
            return ""
        return "\n".join(line[1] for line in result if line and len(line) > 1).strip()

    @staticmethod
    def extract_text(file_path: Path) -> list[dict]:
        pages = []
        try:
            doc = pymupdf.open(file_path)
        except Exception as e:
            raise DocumentProcessingError(f"Failed to open PDF: {e!s}") from e

        try:
            if doc.is_encrypted:
                raise DocumentProcessingError("Password-protected PDFs are not supported")

            for page_num in range(len(doc)):
                page = doc[page_num]
                text = (page.get_text("text") or "").strip()
                if not text:
                    text = PDFService._extract_page_ocr(page)
                pages.append({
                    "page_number": page_num + 1,
                    "text": text,
                })
        finally:
            doc.close()

        return pages

    @staticmethod
    def get_page_count(file_path: Path) -> int:
        try:
            doc = pymupdf.open(file_path)
            count = len(doc)
            doc.close()
            return count
        except Exception as e:
            raise DocumentProcessingError(f"Failed to get page count: {e!s}") from e

    @staticmethod
    def is_valid_pdf(file_path: Path) -> bool:
        try:
            doc = pymupdf.open(file_path)
            doc.close()
            return True
        except Exception:
            return False
