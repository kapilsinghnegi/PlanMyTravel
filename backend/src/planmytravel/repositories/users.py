from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.auth import AuthenticatedTokenClaims
from planmytravel.models.user import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_subject(self, auth_subject: str) -> User | None:
        result = await self.session.execute(select(User).where(User.auth_subject == auth_subject))
        return result.scalar_one_or_none()

    async def get_or_create_from_claims(self, claims: AuthenticatedTokenClaims) -> User:
        user, _ = await self.resolve_or_upsert_from_claims(claims)
        return user

    async def resolve_or_upsert_from_claims(
        self, claims: AuthenticatedTokenClaims
    ) -> tuple[User, bool]:
        """Resolve user by verified auth_subject, returning ``(user, mutated)``."""
        user = await self.get_by_subject(claims.auth_subject)
        if user is not None:
            updated = False
            if claims.email and user.email != claims.email:
                user.email = claims.email
                updated = True
            if claims.name and user.name != claims.name:
                user.name = claims.name
                updated = True
            if claims.avatar_url and user.avatar_url != claims.avatar_url:
                user.avatar_url = claims.avatar_url
                updated = True
            if updated:
                await self.session.flush()
            return user, updated

        try:
            async with self.session.begin_nested():
                created = User(
                    auth_subject=claims.auth_subject,
                    email=claims.email,
                    name=claims.name,
                    avatar_url=claims.avatar_url,
                )
                self.session.add(created)
                await self.session.flush()
                return created, True
        except IntegrityError:
            existing = await self.get_by_subject(claims.auth_subject)
            if existing is None:
                raise
            return existing, False
