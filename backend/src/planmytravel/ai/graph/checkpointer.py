"""SQLAlchemy-backed LangGraph checkpoint saver scoped to (trip_id, owner_scope)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.core.auth import RequestIdentity
from planmytravel.models.checkpoint import LangGraphCheckpoint, LangGraphCheckpointWrite


def build_owner_scope(identity: RequestIdentity) -> str:
    """Return canonical owner key isolating authenticated users and guest sessions."""
    if identity.is_authenticated and identity.user_id is not None:
        return f"user:{identity.user_id}"
    if identity.guest_session_id is not None:
        return f"guest:{identity.guest_session_id}"
    raise ValueError("Request identity must have user_id or guest_session_id")


def build_trip_thread_id(trip_id: uuid.UUID | str, identity: RequestIdentity) -> str:
    """Build an owner-bound thread identifier that cannot alias across users or trips."""
    return f"trip:{trip_id}:{build_owner_scope(identity)}"


def _as_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def migrate_trip_checkpoints(
    session: AsyncSession,
    *,
    trip_ids: Sequence[uuid.UUID],
    old_owner_scope: str,
    new_owner_scope: str,
) -> int:
    """Atomically migrate LangGraph checkpoint threads when guest trips are claimed.

    Updates both ``langgraph_checkpoints`` and ``langgraph_checkpoint_writes`` in the
    caller's active transaction so no stale guest checkpoints remain and pending
    conversation state transitions cleanly to the authenticated owner.
    """
    if not trip_ids or old_owner_scope == new_owner_scope:
        return 0

    migrated = 0
    for trip_id in trip_ids:
        old_thread_id = f"trip:{trip_id}:{old_owner_scope}"
        new_thread_id = f"trip:{trip_id}:{new_owner_scope}"

        existing_old = (
            await session.execute(
                select(LangGraphCheckpoint.checkpoint_id)
                .where(
                    LangGraphCheckpoint.trip_id == trip_id,
                    LangGraphCheckpoint.owner_scope == old_owner_scope,
                    LangGraphCheckpoint.thread_id == old_thread_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing_old is None:
            continue

        # Clear any pre-existing target rows defensively before moving guest state.
        await session.execute(
            delete(LangGraphCheckpointWrite).where(
                LangGraphCheckpointWrite.trip_id == trip_id,
                LangGraphCheckpointWrite.thread_id == new_thread_id,
            )
        )
        await session.execute(
            delete(LangGraphCheckpoint).where(
                LangGraphCheckpoint.trip_id == trip_id,
                LangGraphCheckpoint.thread_id == new_thread_id,
            )
        )
        await session.execute(
            update(LangGraphCheckpoint)
            .where(
                LangGraphCheckpoint.trip_id == trip_id,
                LangGraphCheckpoint.owner_scope == old_owner_scope,
                LangGraphCheckpoint.thread_id == old_thread_id,
            )
            .values(thread_id=new_thread_id, owner_scope=new_owner_scope)
        )
        await session.execute(
            update(LangGraphCheckpointWrite)
            .where(
                LangGraphCheckpointWrite.trip_id == trip_id,
                LangGraphCheckpointWrite.owner_scope == old_owner_scope,
                LangGraphCheckpointWrite.thread_id == old_thread_id,
            )
            .values(thread_id=new_thread_id, owner_scope=new_owner_scope)
        )
        migrated += 1

    await session.flush()
    return migrated


async def prune_checkpoints(
    session: AsyncSession,
    *,
    keep_latest: int = 10,
    max_age_days: int = 30,
    active_grace_seconds: int = 300,
    now: datetime | None = None,
) -> int:
    """Safely prune obsolete LangGraph checkpoints and their pending writes.

    Guarantees:
    - Always preserves at least the latest usable checkpoint per (thread_id, checkpoint_ns).
    - Skips any thread with activity inside ``active_grace_seconds`` to protect active runs.
    - Clears dangling ``parent_checkpoint_id`` references on retained rows before deleting.
    - Deletes ``langgraph_checkpoint_writes`` alongside pruned checkpoints.
    """
    keep_n = max(1, keep_latest)
    current_time = _as_aware(now or datetime.now(UTC))
    grace_cutoff = current_time - timedelta(seconds=max(0, active_grace_seconds))
    age_cutoff = current_time - timedelta(days=max(1, max_age_days))

    thread_pairs = (
        await session.execute(
            select(LangGraphCheckpoint.thread_id, LangGraphCheckpoint.checkpoint_ns).distinct()
        )
    ).all()

    deleted_total = 0
    for thread_id, checkpoint_ns in thread_pairs:
        rows = list(
            (
                await session.execute(
                    select(LangGraphCheckpoint)
                    .where(
                        LangGraphCheckpoint.thread_id == thread_id,
                        LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                    )
                    .order_by(
                        LangGraphCheckpoint.created_at.desc(),
                        LangGraphCheckpoint.checkpoint_id.desc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        if len(rows) <= 1:
            continue

        newest_created = _as_aware(rows[0].created_at)
        if active_grace_seconds > 0 and newest_created >= grace_cutoff:
            continue

        pruned_ids: list[str] = []
        retained_rows: list[LangGraphCheckpoint] = []
        for idx, row in enumerate(rows):
            if idx == 0:
                retained_rows.append(row)
                continue
            row_created = _as_aware(row.created_at)
            if idx >= keep_n or row_created < age_cutoff:
                pruned_ids.append(row.checkpoint_id)
            else:
                retained_rows.append(row)

        if not pruned_ids:
            continue

        pruned_set = set(pruned_ids)
        for retained in retained_rows:
            if retained.parent_checkpoint_id in pruned_set:
                retained.parent_checkpoint_id = None
        await session.flush()

        await session.execute(
            delete(LangGraphCheckpointWrite).where(
                LangGraphCheckpointWrite.thread_id == thread_id,
                LangGraphCheckpointWrite.checkpoint_ns == checkpoint_ns,
                LangGraphCheckpointWrite.checkpoint_id.in_(pruned_ids),
            )
        )
        await session.execute(
            delete(LangGraphCheckpoint).where(
                LangGraphCheckpoint.thread_id == thread_id,
                LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                LangGraphCheckpoint.checkpoint_id.in_(pruned_ids),
            )
        )
        deleted_total += len(pruned_ids)

    await session.flush()
    return deleted_total


class SQLAlchemyCheckpointSaver(BaseCheckpointSaver[str]):
    """Async PostgreSQL/SQLite LangGraph checkpointer supporting shared or pooled sessions."""

    def __init__(self, session_or_factory: AsyncSession | async_sessionmaker[AsyncSession]) -> None:
        super().__init__()
        self._lock = asyncio.Lock()
        if isinstance(session_or_factory, AsyncSession):
            self._shared_session: AsyncSession | None = session_or_factory
            self._session_factory: async_sessionmaker[AsyncSession] | None = None
        else:
            self._shared_session = None
            self._session_factory = session_or_factory

    @asynccontextmanager
    async def _acquire_session(self, *, commit: bool = False) -> AsyncIterator[AsyncSession]:
        async with self._lock:
            if self._shared_session is not None:
                yield self._shared_session
                if commit:
                    await self._shared_session.flush()
                return
            assert self._session_factory is not None
            async with self._session_factory() as cp_session:
                yield cp_session
                if commit:
                    await cp_session.commit()

    def _scope_from_config(self, config: RunnableConfig) -> tuple[str, str, uuid.UUID, str]:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable["thread_id"])
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        raw_trip_id = configurable.get("trip_id")
        trip_uuid = (
            raw_trip_id if isinstance(raw_trip_id, uuid.UUID) else uuid.UUID(str(raw_trip_id))
        )
        owner_scope = str(configurable.get("owner_scope", "")).strip()
        if not owner_scope:
            raise ValueError("owner_scope is required in checkpoint configurable")
        expected_prefix = f"trip:{trip_uuid}:{owner_scope}"
        if thread_id != expected_prefix:
            raise PermissionError("Checkpoint thread_id does not match trip and owner scope")
        return thread_id, checkpoint_ns, trip_uuid, owner_scope

    async def _load_pending_writes(
        self,
        cp_session: AsyncSession,
        *,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
        trip_uuid: uuid.UUID,
        owner_scope: str,
    ) -> list[tuple[str, str, Any]]:
        stmt = (
            select(LangGraphCheckpointWrite)
            .where(
                LangGraphCheckpointWrite.thread_id == thread_id,
                LangGraphCheckpointWrite.checkpoint_ns == checkpoint_ns,
                LangGraphCheckpointWrite.checkpoint_id == checkpoint_id,
                LangGraphCheckpointWrite.trip_id == trip_uuid,
                LangGraphCheckpointWrite.owner_scope == owner_scope,
            )
            .order_by(LangGraphCheckpointWrite.task_id, LangGraphCheckpointWrite.idx)
        )
        rows = (await cp_session.execute(stmt)).scalars().all()
        return [
            (row.task_id, row.channel, self.serde.loads_typed((row.type, row.value)))
            for row in rows
        ]

    def _to_tuple(
        self,
        row: LangGraphCheckpoint,
        pending_writes: list[tuple[str, str, Any]],
    ) -> CheckpointTuple:
        checkpoint: Checkpoint = self.serde.loads_typed((row.type, row.checkpoint))
        metadata: CheckpointMetadata = self.serde.loads_typed(
            (row.metadata_type, row.metadata_payload)
        )
        config: RunnableConfig = {
            "configurable": {
                "thread_id": row.thread_id,
                "checkpoint_ns": row.checkpoint_ns,
                "checkpoint_id": row.checkpoint_id,
                "trip_id": str(row.trip_id),
                "owner_scope": row.owner_scope,
            }
        }
        parent_config: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                    "trip_id": str(row.trip_id),
                    "owner_scope": row.owner_scope,
                }
            }
            if row.parent_checkpoint_id
            else None
        )
        return CheckpointTuple(
            config=config,
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_config,
            pending_writes=pending_writes,
        )

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id, checkpoint_ns, trip_uuid, owner_scope = self._scope_from_config(config)
        checkpoint_id = get_checkpoint_id(config)

        async with self._acquire_session(commit=False) as cp_session:
            with cp_session.no_autoflush:
                stmt = select(LangGraphCheckpoint).where(
                    LangGraphCheckpoint.thread_id == thread_id,
                    LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                    LangGraphCheckpoint.trip_id == trip_uuid,
                    LangGraphCheckpoint.owner_scope == owner_scope,
                )
                if checkpoint_id:
                    stmt = stmt.where(LangGraphCheckpoint.checkpoint_id == checkpoint_id)
                else:
                    stmt = stmt.order_by(LangGraphCheckpoint.checkpoint_id.desc()).limit(1)

                row = (await cp_session.execute(stmt)).scalar_one_or_none()
                if row is None:
                    return None

                pending = await self._load_pending_writes(
                    cp_session,
                    thread_id=thread_id,
                    checkpoint_ns=checkpoint_ns,
                    checkpoint_id=row.checkpoint_id,
                    trip_uuid=trip_uuid,
                    owner_scope=owner_scope,
                )
                return self._to_tuple(row, pending)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        if config is None:
            return
        thread_id, checkpoint_ns, trip_uuid, owner_scope = self._scope_from_config(config)
        tuples: list[CheckpointTuple] = []
        async with self._acquire_session(commit=False) as cp_session:
            with cp_session.no_autoflush:
                stmt = select(LangGraphCheckpoint).where(
                    LangGraphCheckpoint.thread_id == thread_id,
                    LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                    LangGraphCheckpoint.trip_id == trip_uuid,
                    LangGraphCheckpoint.owner_scope == owner_scope,
                )
                if checkpoint_id := get_checkpoint_id(config):
                    stmt = stmt.where(LangGraphCheckpoint.checkpoint_id == checkpoint_id)
                if before_id := get_checkpoint_id(before) if before else None:
                    stmt = stmt.where(LangGraphCheckpoint.checkpoint_id < before_id)
                stmt = stmt.order_by(LangGraphCheckpoint.checkpoint_id.desc())
                if limit is not None:
                    stmt = stmt.limit(limit)

                rows = (await cp_session.execute(stmt)).scalars().all()
                for row in rows:
                    metadata = self.serde.loads_typed((row.metadata_type, row.metadata_payload))
                    if filter and not all(metadata.get(k) == v for k, v in filter.items()):
                        continue
                    pending = await self._load_pending_writes(
                        cp_session,
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=row.checkpoint_id,
                        trip_uuid=trip_uuid,
                        owner_scope=owner_scope,
                    )
                    tuples.append(self._to_tuple(row, pending))
        for item in tuples:
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        del new_versions
        thread_id, checkpoint_ns, trip_uuid, owner_scope = self._scope_from_config(config)
        parent_id = get_checkpoint_id(config)
        cp_type, cp_bytes = self.serde.dumps_typed(checkpoint)
        meta_type, meta_bytes = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))

        async with self._acquire_session(commit=True) as cp_session:
            with cp_session.no_autoflush:
                existing = await cp_session.get(
                    LangGraphCheckpoint,
                    (thread_id, checkpoint_ns, checkpoint["id"]),
                )
            if existing is not None:
                existing.parent_checkpoint_id = parent_id
                existing.type = cp_type
                existing.checkpoint = cp_bytes
                existing.metadata_type = meta_type
                existing.metadata_payload = meta_bytes
            else:
                cp_session.add(
                    LangGraphCheckpoint(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint["id"],
                        trip_id=trip_uuid,
                        owner_scope=owner_scope,
                        parent_checkpoint_id=parent_id,
                        type=cp_type,
                        checkpoint=cp_bytes,
                        metadata_type=meta_type,
                        metadata_payload=meta_bytes,
                    )
                )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
                "trip_id": str(trip_uuid),
                "owner_scope": owner_scope,
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id, checkpoint_ns, trip_uuid, owner_scope = self._scope_from_config(config)
        checkpoint_id = str(config["configurable"]["checkpoint_id"])

        async with self._acquire_session(commit=True) as cp_session:
            for pos, (channel, value) in enumerate(writes):
                idx = WRITES_IDX_MAP.get(channel, pos)
                with cp_session.no_autoflush:
                    existing = await cp_session.get(
                        LangGraphCheckpointWrite,
                        (thread_id, checkpoint_ns, checkpoint_id, task_id, idx),
                    )
                if existing is not None and idx >= 0:
                    continue
                val_type, val_bytes = self.serde.dumps_typed(value)
                if existing is not None:
                    existing.channel = channel
                    existing.type = val_type
                    existing.value = val_bytes
                    existing.task_path = task_path
                else:
                    cp_session.add(
                        LangGraphCheckpointWrite(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            checkpoint_id=checkpoint_id,
                            task_id=task_id,
                            idx=idx,
                            trip_id=trip_uuid,
                            owner_scope=owner_scope,
                            channel=channel,
                            type=val_type,
                            value=val_bytes,
                            task_path=task_path,
                        )
                    )

    async def adelete_thread(self, thread_id: str) -> None:
        async with self._acquire_session(commit=True) as cp_session:
            await cp_session.execute(
                delete(LangGraphCheckpointWrite).where(
                    LangGraphCheckpointWrite.thread_id == thread_id
                )
            )
            await cp_session.execute(
                delete(LangGraphCheckpoint).where(LangGraphCheckpoint.thread_id == thread_id)
            )
