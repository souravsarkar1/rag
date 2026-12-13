from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation
from app.models.message import Message, MessageRole
from app.services.ollama_service import OllamaService
from app.services.rag_service import RAGService
from app.services.vector_service import VectorService


class ChatService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.ollama = OllamaService()
        self.vector_service = VectorService(session, self.ollama)
        self.rag_service = RAGService(self.vector_service, self.ollama)

    async def create_conversation(self, user_id: str, title: str = "New Conversation") -> Conversation:
        conversation = Conversation(
            user_id=user_id,
            title=title,
        )
        self.session.add(conversation)
        await self.session.flush()
        await self.session.refresh(conversation)
        return conversation

    async def get_conversation(self, conversation_id: str, user_id: str) -> Conversation:
        result = await self.session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        conversation = result.scalar_one_or_none()
        if not conversation:
            raise NotFoundError("Conversation not found")
        return conversation

    async def list_conversations(
        self,
        user_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[tuple[Conversation, int]], int]:
        msg_count_subq = (
            select(
                Message.conversation_id,
                func.count(Message.id).label("message_count"),
            )
            .group_by(Message.conversation_id)
            .subquery()
        )

        stmt = (
            select(
                Conversation,
                func.coalesce(msg_count_subq.c.message_count, 0).label("message_count"),
                func.count(Conversation.id).over().label("total_count"),
            )
            .outerjoin(msg_count_subq, Conversation.id == msg_count_subq.c.conversation_id)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        rows_raw = (await self.session.execute(stmt)).all()
        if not rows_raw:
            return [], 0

        total = int(rows_raw[0].total_count or 0)
        rows = [(row.Conversation, int(row.message_count)) for row in rows_raw]
        return rows, total

    async def delete_conversation(self, conversation_id: str, user_id: str) -> bool:
        conversation = await self.get_conversation(conversation_id, user_id)
        await self.session.delete(conversation)
        await self.session.flush()
        return True

    async def get_conversation_messages(
        self,
        conversation_id: str,
        user_id: str,
    ) -> list[Message]:
        conversation = await self.get_conversation(conversation_id, user_id)

        result = await self.session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
        )
        return list(result.scalars().all())

    async def send_message(
        self,
        user_id: str,
        question: str,
        conversation_id: str | None = None,
    ) -> tuple[Conversation, Message, Message]:
        now = datetime.now(UTC)
        history: list[dict] = []
        if conversation_id:
            conversation = await self.get_conversation(conversation_id, user_id)
            recent_stmt = (
                select(Message.role, Message.content)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.created_at.desc())
                .limit(6)
            )
            recent_rows = (await self.session.execute(recent_stmt)).all()
            history = [
                {"role": row.role.value, "content": row.content}
                for row in reversed(recent_rows)
            ]
        else:
            clean_q = " ".join(question.strip().split())
            title = (clean_q[:57] + "...") if len(clean_q) > 60 else (clean_q or "New Conversation")
            conversation = Conversation(
                id=str(uuid4()),
                user_id=user_id,
                title=title,
                created_at=now,
                updated_at=now,
            )
            self.session.add(conversation)

        user_message = Message(
            id=str(uuid4()),
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content=question,
            sources=[],
            created_at=now,
            updated_at=now,
        )

        rag_result = await self.rag_service.answer_question(
            question,
            user_id,
            history=history,
        )

        reply_time = datetime.now(UTC)
        assistant_message = Message(
            id=str(uuid4()),
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=rag_result["answer"],
            sources=rag_result["sources"],
            created_at=reply_time,
            updated_at=reply_time,
        )
        conversation.updated_at = reply_time

        self.session.add(user_message)
        self.session.add(assistant_message)
        await self.session.flush()

        return conversation, user_message, assistant_message

    async def close(self) -> None:
        await self.ollama.close()
