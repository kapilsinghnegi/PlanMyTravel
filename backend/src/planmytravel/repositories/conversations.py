import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.conversation import Conversation


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, *, trip_id: uuid.UUID) -> Conversation:
        conversation = Conversation(trip_id=trip_id)
        self.session.add(conversation)
        await self.session.flush()
        return conversation

    async def get_by_trip_id(self, trip_id: uuid.UUID) -> Conversation | None:
        result = await self.session.execute(
            select(Conversation).where(Conversation.trip_id == trip_id)
        )
        return result.scalar_one_or_none()
