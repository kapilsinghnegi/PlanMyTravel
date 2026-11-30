import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.message import Message, MessageRole


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        *,
        conversation_id: uuid.UUID,
        role: MessageRole,
        content: str,
        client_message_id: uuid.UUID | None = None,
        evidence_metadata: dict[str, Any] | None = None,
    ) -> Message:
        result = await self.session.execute(
            select(func.coalesce(func.max(Message.ordinal), 0)).where(
                Message.conversation_id == conversation_id
            )
        )
        next_ordinal = int(result.scalar_one()) + 1
        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            client_message_id=client_message_id,
            evidence_metadata=evidence_metadata,
            ordinal=next_ordinal,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def list_by_conversation(
        self,
        conversation_id: uuid.UUID,
        *,
        limit: int | None = None,
    ) -> list[Message]:
        statement = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.ordinal)
        )
        if limit is not None:
            statement = statement.limit(limit)
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def get_by_client_message_id(
        self,
        conversation_id: uuid.UUID,
        client_message_id: uuid.UUID,
    ) -> Message | None:
        result = await self.session.execute(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.client_message_id == client_message_id,
            )
        )
        return result.scalar_one_or_none()
