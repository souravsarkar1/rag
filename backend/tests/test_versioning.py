from io import BytesIO

from httpx import AsyncClient


class TestVersioning:
    async def test_replace_document(self, client: AsyncClient, auth_headers):
        pdf_content_v1 = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        upload_response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("v1.pdf", BytesIO(pdf_content_v1), "application/pdf")},
            headers=auth_headers,
        )
        document_id = upload_response.json()["id"]

        pdf_content_v2 = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        replace_response = await client.post(
            f"/api/v1/documents/{document_id}/replace",
            files={"file": ("v2.pdf", BytesIO(pdf_content_v2), "application/pdf")},
            headers=auth_headers,
        )
        assert replace_response.status_code == 201
        data = replace_response.json()
        assert "new_document_id" in data
        assert data["new_document_id"] != document_id

    async def test_old_version_preserved_on_processing_failure(self, client: AsyncClient, auth_headers):
        pdf_content_v1 = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        upload_response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("v1.pdf", BytesIO(pdf_content_v1), "application/pdf")},
            headers=auth_headers,
        )
        document_id = upload_response.json()["id"]

        with patch("app.services.pdf_service.PDFService.extract_text") as mock_extract:
            mock_extract.side_effect = Exception("Processing failed")

            pdf_content_v2 = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

            replace_response = await client.post(
                f"/api/v1/documents/{document_id}/replace",
                files={"file": ("v2.pdf", BytesIO(pdf_content_v2), "application/pdf")},
                headers=auth_headers,
            )
            new_document_id = replace_response.json()["new_document_id"]

            from sqlalchemy import select

            from app.db.database import get_session_context
            from app.models.document import Document, DocumentStatus

            async with get_session_context() as session:
                result = await session.execute(select(Document).where(Document.id == document_id))
                old_doc = result.scalar_one()
                assert old_doc.is_active_version is True
                assert old_doc.status == DocumentStatus.PROCESSED

                result = await session.execute(select(Document).where(Document.id == new_document_id))
                new_doc = result.scalar_one()
                assert new_doc.is_active_version is False
                assert new_doc.status == DocumentStatus.FAILED

    async def test_new_version_activated_after_success(self, client: AsyncClient, auth_headers):
        with patch("app.services.pdf_service.PDFService.extract_text") as mock_extract:
            mock_extract.return_value = [
                {"page_number": 1, "text": "New content for version 2"}
            ]

            pdf_content_v1 = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

            upload_response = await client.post(
                "/api/v1/documents/upload",
                files={"file": ("v1.pdf", BytesIO(pdf_content_v1), "application/pdf")},
                headers=auth_headers,
            )
            document_id = upload_response.json()["id"]

            pdf_content_v2 = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

            replace_response = await client.post(
                f"/api/v1/documents/{document_id}/replace",
                files={"file": ("v2.pdf", BytesIO(pdf_content_v2), "application/pdf")},
                headers=auth_headers,
            )
            new_document_id = replace_response.json()["new_document_id"]

            import asyncio
            await asyncio.sleep(2)

            from sqlalchemy import select

            from app.db.database import get_session_context
            from app.models.document import Document

            async with get_session_context() as session:
                result = await session.execute(select(Document).where(Document.id == document_id))
                old_doc = result.scalar_one()
                assert old_doc.is_active_version is False

                result = await session.execute(select(Document).where(Document.id == new_document_id))
                new_doc = result.scalar_one()
                assert new_doc.is_active_version is True
                assert new_doc.status == DocumentStatus.PROCESSED


from unittest.mock import patch

from app.models.document import DocumentStatus
