from io import BytesIO

from httpx import AsyncClient


class TestDocuments:
    async def test_upload_valid_pdf(self, client: AsyncClient, auth_headers):
        pdf_content = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.pdf", BytesIO(pdf_content), "application/pdf")},
            headers=auth_headers,
        )
        assert response.status_code == 201
        data = response.json()
        assert "id" in data
        assert data["original_filename"] == "test.pdf"
        assert data["status"] == "pending"

    async def test_upload_invalid_file_type(self, client: AsyncClient, auth_headers):
        response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.txt", BytesIO(b"not a pdf"), "text/plain")},
            headers=auth_headers,
        )
        assert response.status_code == 422

    async def test_upload_oversized_file(self, client: AsyncClient, auth_headers):
        large_content = b"%PDF-1.4\n" + b"x" * (26 * 1024 * 1024)

        response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("large.pdf", BytesIO(large_content), "application/pdf")},
            headers=auth_headers,
        )
        assert response.status_code == 422

    async def test_upload_invalid_pdf_signature(self, client: AsyncClient, auth_headers):
        response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("fake.pdf", BytesIO(b"not a real pdf"), "application/pdf")},
            headers=auth_headers,
        )
        assert response.status_code == 422

    async def test_list_documents(self, client: AsyncClient, auth_headers):
        response = await client.get("/api/v1/documents", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert "documents" in data
        assert "total" in data

    async def test_list_documents_with_search(self, client: AsyncClient, auth_headers):
        response = await client.get("/api/v1/documents?search=test", headers=auth_headers)
        assert response.status_code == 200

    async def test_get_document(self, client: AsyncClient, auth_headers):
        pdf_content = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        upload_response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.pdf", BytesIO(pdf_content), "application/pdf")},
            headers=auth_headers,
        )
        document_id = upload_response.json()["id"]

        response = await client.get(f"/api/v1/documents/{document_id}", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == document_id

    async def test_get_document_not_found(self, client: AsyncClient, auth_headers):
        response = await client.get("/api/v1/documents/00000000-0000-0000-0000-000000000000", headers=auth_headers)
        assert response.status_code == 404

    async def test_get_document_cross_user_access(self, client: AsyncClient, auth_headers, test_user):
        from app.db.database import get_session_context
        from app.models.document import Document

        async with get_session_context() as session:
            doc = Document(
                user_id=test_user.id,
                original_filename="other.pdf",
                stored_filename="other.pdf",
                file_path="/tmp/other.pdf",
                file_size=100,
                mime_type="application/pdf",
                content_hash="abc123",
            )
            session.add(doc)
            await session.commit()
            await session.refresh(doc)
            other_doc_id = doc.id

        response = await client.get(f"/api/v1/documents/{other_doc_id}", headers=auth_headers)
        assert response.status_code == 404

    async def test_delete_document(self, client: AsyncClient, auth_headers):
        pdf_content = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        upload_response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.pdf", BytesIO(pdf_content), "application/pdf")},
            headers=auth_headers,
        )
        document_id = upload_response.json()["id"]

        response = await client.delete(f"/api/v1/documents/{document_id}", headers=auth_headers)
        assert response.status_code == 204

        get_response = await client.get(f"/api/v1/documents/{document_id}", headers=auth_headers)
        assert get_response.status_code == 404

    async def test_get_document_status(self, client: AsyncClient, auth_headers):
        pdf_content = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

        upload_response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("test.pdf", BytesIO(pdf_content), "application/pdf")},
            headers=auth_headers,
        )
        document_id = upload_response.json()["id"]

        response = await client.get(f"/api/v1/documents/{document_id}/status", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == document_id
        assert "status" in data
