from fastapi import APIRouter, Depends, status

from app.core.dependencies import CurrentUserId, DatabaseSession, PaginationParams
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationResponse,
    MessageResponse,
    SourceCitation,
)
from app.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    session: DatabaseSession,
    user_id: CurrentUserId,
) -> ChatResponse:
    chat_service = ChatService(session)
    conversation, user_message, assistant_message = await chat_service.send_message(
        user_id=user_id,
        question=request.question,
        conversation_id=request.conversation_id,
    )
    await chat_service.close()

    sources = [
        SourceCitation(**source)
        for source in assistant_message.sources
    ]

    return ChatResponse(
        conversation_id=conversation.id,
        message=MessageResponse(
            id=assistant_message.id,
            role=assistant_message.role.value,
            content=assistant_message.content,
            sources=sources,
            created_at=assistant_message.created_at,
        ),
    )


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    session: DatabaseSession,
    user_id: CurrentUserId,
    pagination: PaginationParams,
) -> ConversationListResponse:
    page, page_size = pagination
    chat_service = ChatService(session)
    conversations, total = await chat_service.list_conversations(user_id, page, page_size)
    await chat_service.close()

    total_pages = (total + page_size - 1) // page_size

    return ConversationListResponse(
        conversations=[
            ConversationResponse(
                id=c.id,
                title=c.title,
                created_at=c.created_at,
                updated_at=c.updated_at,
                message_count=msg_count,
            )
            for c, msg_count in conversations
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    session: DatabaseSession,
    user_id: CurrentUserId,
    conversation_id: str,
) -> ConversationDetailResponse:
    chat_service = ChatService(session)
    conversation = await chat_service.get_conversation(conversation_id, user_id)
    messages = await chat_service.get_conversation_messages(conversation_id, user_id)
    await chat_service.close()

    return ConversationDetailResponse(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[
            MessageResponse(
                id=m.id,
                role=m.role.value,
                content=m.content,
                sources=[SourceCitation(**s) for s in m.sources],
                created_at=m.created_at,
            )
            for m in messages
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    session: DatabaseSession,
    user_id: CurrentUserId,
    conversation_id: str,
) -> None:
    chat_service = ChatService(session)
    await chat_service.delete_conversation(conversation_id, user_id)
    await chat_service.close()


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageResponse])
async def get_messages(
    session: DatabaseSession,
    user_id: CurrentUserId,
    conversation_id: str,
) -> list[MessageResponse]:
    chat_service = ChatService(session)
    messages = await chat_service.get_conversation_messages(conversation_id, user_id)
    await chat_service.close()

    return [
        MessageResponse(
            id=m.id,
            role=m.role.value,
            content=m.content,
            sources=[SourceCitation(**s) for s in m.sources],
            created_at=m.created_at,
        )
        for m in messages
    ]
