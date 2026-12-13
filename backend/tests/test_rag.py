from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient


class TestRAG:
    @pytest.fixture
    def mock_ollama(self):
        with patch("app.services.ollama_service.OllamaService") as mock:
            service = AsyncMock()
            service.generate_embedding = AsyncMock(return_value=[0.1] * 768)
            service.generate_embeddings_batch = AsyncMock(return_value=[[0.1] * 768])
            service.chat_completion = AsyncMock(return_value="The notice period is 30 days.")
            service.check_model_availability = AsyncMock(return_value=True)
            service.health_check = AsyncMock(return_value=True)
            mock.return_value = service
            yield service

    async def test_chat_creates_conversation(self, client: AsyncClient, auth_headers, mock_ollama):
        response = await client.post(
            "/api/v1/chat",
            json={"question": "What is the notice period?"},
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert "conversation_id" in data
        assert "message" in data
        assert data["message"]["role"] == "assistant"

    async def test_chat_uses_existing_conversation(self, client: AsyncClient, auth_headers, mock_ollama):
        response1 = await client.post(
            "/api/v1/chat",
            json={"question": "First question"},
            headers=auth_headers,
        )
        conversation_id = response1.json()["conversation_id"]

        response2 = await client.post(
            "/api/v1/chat",
            json={"conversation_id": conversation_id, "question": "Second question"},
            headers=auth_headers,
        )
        assert response2.status_code == 200
        assert response2.json()["conversation_id"] == conversation_id

    async def test_chat_cross_user_conversation_access(self, client: AsyncClient, auth_headers, test_user, mock_ollama):
        from app.db.database import get_session_context
        from app.models.conversation import Conversation

        async with get_session_context() as session:
            conv = Conversation(user_id=test_user.id, title="Other User's Conversation")
            session.add(conv)
            await session.commit()
            await session.refresh(conv)
            other_conv_id = conv.id

        response = await client.post(
            "/api/v1/chat",
            json={"conversation_id": other_conv_id, "question": "Question"},
            headers=auth_headers,
        )
        assert response.status_code == 404

    async def test_list_conversations(self, client: AsyncClient, auth_headers, mock_ollama):
        await client.post(
            "/api/v1/chat",
            json={"question": "Question 1"},
            headers=auth_headers,
        )
        await client.post(
            "/api/v1/chat",
            json={"question": "Question 2"},
            headers=auth_headers,
        )

        response = await client.get("/api/v1/chat/conversations", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1

    async def test_get_conversation_detail(self, client: AsyncClient, auth_headers, mock_ollama):
        chat_response = await client.post(
            "/api/v1/chat",
            json={"question": "Test question"},
            headers=auth_headers,
        )
        conversation_id = chat_response.json()["conversation_id"]

        response = await client.get(f"/api/v1/chat/conversations/{conversation_id}", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == conversation_id
        assert len(data["messages"]) == 2

    async def test_delete_conversation(self, client: AsyncClient, auth_headers, mock_ollama):
        chat_response = await client.post(
            "/api/v1/chat",
            json={"question": "Test question"},
            headers=auth_headers,
        )
        conversation_id = chat_response.json()["conversation_id"]

        response = await client.delete(f"/api/v1/chat/conversations/{conversation_id}", headers=auth_headers)
        assert response.status_code == 204

        get_response = await client.get(f"/api/v1/chat/conversations/{conversation_id}", headers=auth_headers)
        assert get_response.status_code == 404

    async def test_insufficient_context_response(self, client: AsyncClient, auth_headers):
        with patch("app.services.ollama_service.OllamaService") as mock:
            service = AsyncMock()
            service.generate_embedding = AsyncMock(return_value=[0.1] * 768)
            service.chat_completion = AsyncMock(return_value="I could not find sufficient information.")
            mock.return_value = service

            response = await client.post(
                "/api/v1/chat",
                json={"question": "What is the meaning of life?"},
                headers=auth_headers,
            )
            assert response.status_code == 200
            data = response.json()
            assert data["message"]["content"] == "I could not find sufficient information."

    async def test_citation_generation(self, client: AsyncClient, auth_headers):
        with patch("app.services.ollama_service.OllamaService") as mock:
            service = AsyncMock()
            service.generate_embedding = AsyncMock(return_value=[0.1] * 768)
            service.generate_embeddings_batch = AsyncMock(return_value=[[0.1] * 768])
            service.chat_completion = AsyncMock(return_value="Answer with [Document: test.pdf, page 1] citation.")
            mock.return_value = service

            response = await client.post(
                "/api/v1/chat",
                json={"question": "Test question"},
                headers=auth_headers,
            )
            assert response.status_code == 200
            data = response.json()
            assert "sources" in data["message"]
