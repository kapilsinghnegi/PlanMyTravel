"""Unified itinerary domain service: editing, AI proposals, versioning & finalization."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.router import LLMRouter
from planmytravel.core.auth import RequestIdentity, coerce_identity
from planmytravel.core.config import Settings
from planmytravel.core.encryption import CredentialEncryptionError
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    AppError,
    InvalidStateTransitionError,
    ItineraryActivityNotFoundError,
    ItineraryDayNotFoundError,
    ItineraryNotFoundError,
    LLMProviderError,
    ProposalNotFoundError,
    StaleProposalError,
    TripNotFoundError,
    VersionConflictError,
)
from planmytravel.db.base import utcnow
from planmytravel.models.itinerary import (
    CheckpointSourceType,
    EditOperationType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEditProposal,
    ItineraryGenerationJob,
    ItineraryStatus,
    ProposalStatus,
)
from planmytravel.models.research import ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.editor import (
    apply_operations_to_snapshot,
    compare_snapshots,
    compute_change_stats,
    has_meaningful_content_change,
    parse_trip_constraints,
    snapshot_from_itinerary,
)
from planmytravel.planning.evidence import (
    deduplicate_canonical_sources,
    validate_evidence_refs,
)
from planmytravel.planning.geo.hierarchy import resolve_destination_scope
from planmytravel.repositories.itinerary import (
    ItineraryProposalRepository,
    ItineraryRepository,
)
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.evidence import (
    EvidenceClaimType,
    EvidenceCoverageStatus,
    EvidenceRef,
    EvidenceSource,
)
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityMoveRequest,
    ActivityUpdateRequest,
    AttractionCandidateResponse,
    BudgetImpactSchema,
    DayUpdateRequest,
    EditOperationSchema,
    ItineraryActivityResponse,
    ItineraryComparisonResponse,
    ItineraryCreateRequest,
    ItineraryDayDetailResponse,
    ItineraryDayResponse,
    ItineraryEditProposalResponse,
    ItineraryExportResponse,
    ItineraryJobResponse,
    ItineraryResponse,
    ItineraryUpdateRequest,
    ItineraryVersionSummaryResponse,
    ManualEditConflictSchema,
    PreviewDiffSchema,
    PublicationStatusResponse,
    SaveCheckpointRequest,
    SaveCheckpointResponse,
    TravelTimeImpactSchema,
    ValidationSummarySchema,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.services import requirements as req_service
from planmytravel.services.access import ensure_guest_session_active
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.provider_resolver import ProviderCredentialResolver

_EDITABLE_STATUSES = {ItineraryStatus.DRAFT, ItineraryStatus.REOPENED}


class ItineraryService:
    """Unified business logic and ownership enforcement for trip itineraries."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        editor_agent: ItineraryEditorAgent | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.trip_repo = TripRepository(session)
        self.itinerary_repo = ItineraryRepository(session)
        self.job_repo = ItineraryJobRepository(session)
        self.proposal_repo = ItineraryProposalRepository(session)
        self.editor_agent = editor_agent

    async def _ensure_trip_access(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip:
        trip = await self.trip_repo.get_for_identity(trip_id, identity, for_update=for_update)
        if trip is None:
            raise TripNotFoundError(f"Trip {trip_id} not found")
        ensure_guest_session_active(trip, self.settings)
        return trip

    async def _load_latest_research_data(self, trip_id: uuid.UUID) -> dict[str, Any] | None:
        res = await self.session.execute(
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id)
            .order_by(ResearchResult.is_active.desc(), ResearchResult.created_at.desc())
            .limit(1)
        )
        row = res.scalar_one_or_none()
        if row and isinstance(row.result, dict):
            merged = dict(row.result)
            if row.sources:
                merged["sources"] = row.sources
            return merged
        return None

    def _require_editable(
        self,
        itinerary: Itinerary,
        *,
        expected_version_number: int | None = None,
    ) -> None:
        if expected_version_number is not None and (
            itinerary.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Itinerary has advanced to version {itinerary.version_number} "
                f"(expected version {expected_version_number}). Reload and try again.",
                details={
                    "expected_version": expected_version_number,
                    "current_head_version": itinerary.version_number,
                    "current_head_id": str(itinerary.id),
                },
            )
        if not itinerary.is_active:
            raise InvalidStateTransitionError(
                f"Version {itinerary.version_number} is historical and cannot be modified."
            )
        if itinerary.status not in _EDITABLE_STATUSES:
            raise InvalidStateTransitionError(
                f"Itinerary version {itinerary.version_number} is {itinerary.status.value}. "
                "Reopen it before making changes."
            )

    def _activity_to_response(
        self,
        activity: ItineraryActivity,
        *,
        source_map: dict[str, EvidenceSource] | None = None,
    ) -> ItineraryActivityResponse:
        smap = source_map or {}
        meta = dict(activity.metadata_ or {})
        raw_refs = list(meta.get("evidence_refs") or [])
        if not raw_refs and activity.source_evidence_ids:
            raw_refs = [
                EvidenceRef(
                    claim_type=EvidenceClaimType.ITINERARY_ITEM,
                    claim_key="overview",
                    claim_text=activity.title[:300],
                    source_id=sid,
                    status=(
                        EvidenceCoverageStatus.VERIFIED
                        if sid in smap
                        else EvidenceCoverageStatus.UNVERIFIED
                    ),
                )
                for sid in activity.source_evidence_ids
            ]
        elif not raw_refs and activity.is_custom:
            raw_refs = [
                EvidenceRef(
                    claim_type=EvidenceClaimType.ITINERARY_ITEM,
                    claim_key="overview",
                    claim_text=activity.title[:300],
                    source_id=None,
                    status=EvidenceCoverageStatus.UNVERIFIED,
                    note="Custom user-added activity — no external source attached.",
                )
            ]
        validated_refs = validate_evidence_refs(raw_refs, source_map=smap)
        if meta.get("evidence_stale_after_edit"):
            validated_refs = [
                r.model_copy(
                    update={
                        "status": (
                            EvidenceCoverageStatus.ESTIMATED
                            if r.status == EvidenceCoverageStatus.VERIFIED
                            else r.status
                        ),
                        "note": r.note
                        or "Activity details were manually edited; confirm updated information.",
                    }
                )
                for r in validated_refs
            ]

        return ItineraryActivityResponse(
            id=activity.id,
            day_id=activity.day_id,
            order_index=activity.order_index,
            title=activity.title,
            description=activity.description,
            activity_type=activity.activity_type,
            start_time=activity.start_time,
            end_time=activity.end_time,
            duration_minutes=activity.duration_minutes,
            location_name=activity.location_name,
            location_address=activity.location_address,
            latitude=activity.latitude,
            longitude=activity.longitude,
            cost_amount=activity.cost_amount,
            currency=activity.currency,
            source_evidence_ids=activity.source_evidence_ids or [],
            evidence_refs=validated_refs,
            is_custom=bool(activity.is_custom),
            is_manually_edited=bool(activity.is_manually_edited),
            manually_edited_fields=list(activity.manually_edited_fields or []),
            is_must_visit=bool(activity.is_must_visit),
            metadata=meta,
            created_at=activity.created_at,
            updated_at=activity.updated_at,
        )

    def _day_to_response(
        self,
        day: ItineraryDay,
        *,
        source_map: dict[str, EvidenceSource] | None = None,
    ) -> ItineraryDayResponse:
        activities = [
            self._activity_to_response(act, source_map=source_map) for act in day.activities
        ]
        return ItineraryDayResponse(
            id=day.id,
            itinerary_id=day.itinerary_id,
            day_number=day.day_number,
            date=day.date,
            title=day.title,
            description=day.description,
            notes=day.notes,
            activity_count=len(activities),
            activities=activities,
            created_at=day.created_at,
            updated_at=day.updated_at,
        )

    def _itinerary_to_response(self, itinerary: Itinerary) -> ItineraryResponse:
        gen_meta = dict(itinerary.generation_metadata or {})
        raw_ev_sources = gen_meta.get("evidence_sources") or []
        canon_sources, aliases = deduplicate_canonical_sources(raw_ev_sources)
        source_map: dict[str, EvidenceSource] = {s.id: s for s in canon_sources}
        # Preserve original IDs when serialized metadata used custom or legacy IDs
        for raw_src in raw_ev_sources:
            if isinstance(raw_src, dict) and raw_src.get("id"):
                orig_id = str(raw_src["id"])
                mapped_id = aliases.get(orig_id)
                if mapped_id and mapped_id in source_map:
                    source_map.setdefault(orig_id, source_map[mapped_id])

        days = [self._day_to_response(day, source_map=source_map) for day in itinerary.days]
        total_activities = sum(len(day.activities) for day in itinerary.days)
        all_refs: list[EvidenceRef] = []
        used_source_ids: list[str] = []
        for day in days:
            for act in day.activities:
                for ref in act.evidence_refs:
                    all_refs.append(ref)
                    if ref.source_id and ref.source_id not in used_source_ids:
                        used_source_ids.append(ref.source_id)
        scoped_sources = [source_map[sid] for sid in used_source_ids if sid in source_map]
        return ItineraryResponse(
            id=itinerary.id,
            trip_id=itinerary.trip_id,
            version_number=itinerary.version_number,
            is_active=itinerary.is_active,
            is_head=bool(itinerary.is_active),
            is_currently_finalized=bool(
                itinerary.is_active and itinerary.status == ItineraryStatus.FINALIZED
            ),
            was_ever_finalized=bool(itinerary.was_ever_finalized),
            status=itinerary.status,
            title=itinerary.title,
            description=itinerary.description,
            total_cost=itinerary.total_cost,
            currency=itinerary.currency,
            version_summary=itinerary.version_summary,
            source_type=itinerary.source_type or CheckpointSourceType.INITIAL_GENERATION,
            source_version_id=itinerary.source_version_id,
            parent_version_number=itinerary.parent_version_number,
            change_stats=dict(itinerary.change_stats or {}),
            idempotency_key=itinerary.idempotency_key,
            finalized_at=itinerary.finalized_at,
            reopened_at=itinerary.reopened_at,
            days_count=len(days),
            activities_count=total_activities,
            days=days,
            sources=scoped_sources or canon_sources,
            evidence_refs=all_refs[:60],
            generation_metadata=gen_meta,
            created_at=itinerary.created_at,
            updated_at=itinerary.updated_at,
        )

    def _itinerary_to_summary(self, itinerary: Itinerary) -> ItineraryVersionSummaryResponse:
        total_activities = sum(len(day.activities) for day in itinerary.days)
        return ItineraryVersionSummaryResponse(
            id=itinerary.id,
            trip_id=itinerary.trip_id,
            version_number=itinerary.version_number,
            is_active=itinerary.is_active,
            is_head=bool(itinerary.is_active),
            is_currently_finalized=bool(
                itinerary.is_active and itinerary.status == ItineraryStatus.FINALIZED
            ),
            was_ever_finalized=bool(itinerary.was_ever_finalized),
            status=itinerary.status,
            title=itinerary.title,
            version_summary=itinerary.version_summary,
            source_type=itinerary.source_type or CheckpointSourceType.INITIAL_GENERATION,
            source_version_id=itinerary.source_version_id,
            parent_version_number=itinerary.parent_version_number,
            change_stats=dict(itinerary.change_stats or {}),
            finalized_at=itinerary.finalized_at,
            reopened_at=itinerary.reopened_at,
            days_count=len(itinerary.days),
            activities_count=total_activities,
            total_cost=itinerary.total_cost,
            currency=itinerary.currency,
            created_at=itinerary.created_at,
            updated_at=itinerary.updated_at,
        )

    def _proposal_to_response(
        self, proposal: ItineraryEditProposal
    ) -> ItineraryEditProposalResponse:
        return ItineraryEditProposalResponse(
            id=proposal.id,
            trip_id=proposal.trip_id,
            base_itinerary_id=proposal.base_itinerary_id,
            base_version_number=proposal.base_version_number,
            status=proposal.status,
            user_request=proposal.user_request,
            operations=[EditOperationSchema(**op) for op in (proposal.operations or [])],
            affected_days=list(proposal.affected_days or []),
            explanation=proposal.explanation or "",
            preview_diff=PreviewDiffSchema(**(proposal.preview_diff or {})),
            budget_impact=BudgetImpactSchema(**(proposal.budget_impact or {})),
            travel_time_impact=TravelTimeImpactSchema(**(proposal.travel_time_impact or {})),
            validation_results=ValidationSummarySchema(**(proposal.validation_results or {})),
            manual_conflicts=[
                ManualEditConflictSchema(**c) for c in (proposal.manual_conflicts or [])
            ],
            resulting_itinerary_id=proposal.resulting_itinerary_id,
            decided_at=proposal.decided_at,
            created_at=proposal.created_at,
            updated_at=proposal.updated_at,
        )

    async def _apply_manual_ops_to_itinerary(
        self,
        *,
        trip: Trip,
        itinerary: Itinerary,
        operations: list[EditOperationSchema],
        summary_prefix: str = "Manual edits",
    ) -> Itinerary:
        """Apply validated manual operations using the shared domain engine."""
        research_data = await self._load_latest_research_data(trip.id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        snap = snapshot_from_itinerary(itinerary)
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=constraints.budget_currency or snap.currency,
            payloads=(research_data, snap),
            destination=constraints.destination,
        )
        outcome = apply_operations_to_snapshot(
            snap,
            operations,
            respect_manual_edits=False,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
            fx_rates=fx_rates,
        )
        new_summary = f"{summary_prefix}: {outcome.summary_text}"[:500]
        updated = await self.itinerary_repo.sync_working_snapshot(
            itinerary,
            outcome.after,
            version_summary=new_summary,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip.id, updated.version_number)
        return updated

    # ------------------------------------------------------------------------
    # Core CRUD & Versions
    # ------------------------------------------------------------------------

    async def create_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        payload: ItineraryCreateRequest,
        *,
        commit: bool = True,
    ) -> ItineraryResponse:
        """Create a new major itinerary version for a trip."""
        await self._ensure_trip_access(trip_id, guest_session_id)

        days_data = [
            {
                "day_number": day_req.day_number,
                "date": day_req.date,
                "title": day_req.title,
                "description": day_req.description,
                "notes": day_req.notes,
                "activities": [
                    act_req.model_dump(exclude_unset=True) for act_req in day_req.activities
                ],
            }
            for day_req in payload.days
        ]

        gen_meta = dict(payload.generation_metadata or {})
        if "evidence_sources" not in gen_meta:
            latest_research = await self._load_latest_research_data(trip_id)
            if latest_research and latest_research.get("sources"):
                canon_sources, _ = deduplicate_canonical_sources(latest_research["sources"])
                gen_meta["evidence_sources"] = [s.model_dump(mode="json") for s in canon_sources]

        itinerary = await self.itinerary_repo.create_itinerary(
            trip_id=trip_id,
            title=payload.title,
            description=payload.description,
            total_cost=payload.total_cost,
            currency=payload.currency,
            is_active=payload.is_active,
            version_summary="Initial AI-generated itinerary",
            generation_metadata=gen_meta,
            days_data=days_data,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, itinerary.version_number)
        await self.session.flush()
        if commit:
            await self.session.commit()
            reloaded = await self.itinerary_repo.get_by_id(
                itinerary.id, trip_id=trip_id, populate_existing=True
            )
            assert reloaded is not None
            return self._itinerary_to_response(reloaded)
        return self._itinerary_to_response(itinerary)

    async def get_active_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> ItineraryResponse | None:
        """Get the active itinerary version for a trip, or None if not yet created."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_active_for_trip(trip_id)
        if itinerary is None:
            return None
        return self._itinerary_to_response(itinerary)

    async def list_versions(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> list[ItineraryVersionSummaryResponse]:
        """List all itinerary versions created for a trip."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        versions = await self.itinerary_repo.list_for_trip(trip_id)
        return [self._itinerary_to_summary(v) for v in versions]

    async def get_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
    ) -> ItineraryResponse:
        """Get a specific itinerary by ID."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        return self._itinerary_to_response(itinerary)

    async def update_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        payload: ItineraryUpdateRequest,
    ) -> ItineraryResponse:
        """Update metadata or active flag on an existing itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        if payload.expected_version_number is not None and (
            itinerary.version_number != payload.expected_version_number
        ):
            raise VersionConflictError(
                f"Itinerary version mismatch (expected {payload.expected_version_number}, "
                f"current {itinerary.version_number})"
            )

        if payload.status is not None and payload.status != itinerary.status:
            if payload.status == ItineraryStatus.FINALIZED:
                raise InvalidStateTransitionError(
                    "Use the finalize endpoint to finalize an itinerary."
                )
            if payload.status == ItineraryStatus.REOPENED:
                raise InvalidStateTransitionError(
                    "Use the reopen endpoint to reopen a finalized itinerary."
                )
            raise InvalidStateTransitionError(
                f"Cannot transition itinerary status from '{itinerary.status.value}' "
                f"to '{payload.status.value}' directly."
            )

        if payload.is_active is False:
            raise InvalidStateTransitionError(
                "The active itinerary cannot be deactivated directly."
            )

        has_metadata_changes = any(
            value is not None
            for value in (
                payload.title,
                payload.description,
                payload.total_cost,
                payload.currency,
                payload.generation_metadata,
                payload.version_summary,
            )
        )
        is_activation_switch = payload.is_active is True and not itinerary.is_active
        if is_activation_switch:
            if has_metadata_changes:
                raise InvalidStateTransitionError(
                    f"Version {itinerary.version_number} is historical and cannot be modified."
                )
            if itinerary.status not in _EDITABLE_STATUSES:
                raise InvalidStateTransitionError(
                    f"Version {itinerary.version_number} is {itinerary.status.value} and cannot "
                    "be reactivated directly. Use version restore instead."
                )
        else:
            self._require_editable(
                itinerary,
                expected_version_number=payload.expected_version_number,
            )

        updated = await self.itinerary_repo.update_itinerary(
            itinerary,
            title=payload.title,
            description=payload.description,
            is_active=payload.is_active,
            status=None,
            total_cost=payload.total_cost,
            currency=payload.currency,
            generation_metadata=payload.generation_metadata,
        )
        if payload.version_summary is not None:
            updated.version_summary = payload.version_summary
        if is_activation_switch:
            await self.proposal_repo.mark_stale_pending_expired(trip_id, updated.version_number)
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    # ------------------------------------------------------------------------
    # Version Comparison, Checkpoints, Restoration & Finalization Lifecycle
    # ------------------------------------------------------------------------

    async def compare_versions(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        base_id: uuid.UUID,
        target_id: uuid.UUID,
    ) -> ItineraryComparisonResponse:
        """Compare any two itinerary versions belonging to the same trip."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        base = await self.itinerary_repo.get_by_id(base_id, trip_id=trip_id)
        target = await self.itinerary_repo.get_by_id(target_id, trip_id=trip_id)
        if base is None or target is None:
            raise ItineraryNotFoundError("One or both itinerary versions were not found")

        diff, budget_impact, travel_impact, _ = compare_snapshots(
            snapshot_from_itinerary(base),
            snapshot_from_itinerary(target),
        )
        return ItineraryComparisonResponse(
            base_version=self._itinerary_to_summary(base),
            target_version=self._itinerary_to_summary(target),
            diff=diff,
            budget_impact=budget_impact,
            travel_time_impact=travel_impact,
        )

    async def save_checkpoint(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        payload: SaveCheckpointRequest,
    ) -> SaveCheckpointResponse:
        """Apply accumulated working-copy edits and create an immutable draft HEAD checkpoint."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)

        if payload.idempotency_key:
            existing = await self.itinerary_repo.get_by_idempotency_key(
                trip_id, payload.idempotency_key
            )
            if existing is not None:
                return SaveCheckpointResponse(
                    itinerary=self._itinerary_to_response(existing),
                    checkpoint_created=False,
                    message=f"Already saved as checkpoint v{existing.version_number}.",
                )

        current = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if current is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        if not current.is_active:
            active_head = await self.itinerary_repo.get_active_for_trip(trip_id, for_update=True)
            raise VersionConflictError(
                (
                    f"Version v{current.version_number} is historical. "
                    "Refresh to edit the current version."
                ),
                details={
                    "expected_version": current.version_number,
                    "current_head_version": active_head.version_number if active_head else None,
                    "current_head_id": str(active_head.id) if active_head else None,
                },
            )
        if payload.expected_version_number is not None and (
            current.version_number != payload.expected_version_number
        ):
            raise VersionConflictError(
                f"Active itinerary advanced to v{current.version_number} "
                f"(expected v{payload.expected_version_number}).",
                details={
                    "expected_version": payload.expected_version_number,
                    "current_head_version": current.version_number,
                    "current_head_id": str(current.id),
                },
            )

        snap = snapshot_from_itinerary(current)
        if not payload.operations:
            return SaveCheckpointResponse(
                itinerary=self._itinerary_to_response(current),
                checkpoint_created=False,
                message="No meaningful changes detected; the current itinerary remains unchanged.",
            )

        research_data = await self._load_latest_research_data(trip.id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=constraints.budget_currency or snap.currency,
            payloads=(research_data, snap),
            destination=constraints.destination,
        )
        outcome = apply_operations_to_snapshot(
            snap,
            payload.operations,
            respect_manual_edits=False,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
            fx_rates=fx_rates,
        )
        if not has_meaningful_content_change(outcome.before, outcome.after):
            return SaveCheckpointResponse(
                itinerary=self._itinerary_to_response(current),
                checkpoint_created=False,
                message="No meaningful changes detected; the current itinerary remains unchanged.",
            )

        summary = (
            payload.summary
            or (f"Saved changes from v{current.version_number}: {outcome.summary_text}")[:500]
        )
        stats = compute_change_stats(outcome.preview_diff)
        next_itinerary = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=outcome.after,
            status=ItineraryStatus.DRAFT,
            version_summary=summary,
            source_type=CheckpointSourceType.MANUAL_SAVE,
            source_version_id=current.id,
            parent_version_number=current.version_number,
            change_stats=stats,
            idempotency_key=payload.idempotency_key,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, next_itinerary.version_number)
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            next_itinerary.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return SaveCheckpointResponse(
            itinerary=self._itinerary_to_response(reloaded),
            checkpoint_created=True,
            message=f"Saved checkpoint v{reloaded.version_number}.",
        )

    async def create_checkpoint(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        *,
        summary: str | None = None,
        expected_version_number: int | None = None,
        idempotency_key: str | None = None,
    ) -> ItineraryResponse:
        """Create an explicit immutable checkpoint if not a duplicate idempotent call."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        if idempotency_key:
            existing = await self.itinerary_repo.get_by_idempotency_key(trip_id, idempotency_key)
            if existing is not None:
                return self._itinerary_to_response(existing)

        current = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if current is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(current, expected_version_number=expected_version_number)

        snap = snapshot_from_itinerary(current)
        next_itinerary = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=snap,
            status=ItineraryStatus.DRAFT,
            version_summary=summary or f"Saved checkpoint from v{current.version_number}",
            source_type=CheckpointSourceType.CHECKPOINT,
            source_version_id=current.id,
            parent_version_number=current.version_number,
            idempotency_key=idempotency_key,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, next_itinerary.version_number)
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            next_itinerary.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def restore_version(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        source_itinerary_id: uuid.UUID,
        *,
        expected_active_version_number: int | None = None,
        idempotency_key: str | None = None,
    ) -> ItineraryResponse:
        """Restore a historical snapshot as a new Draft HEAD with current HEAD as its parent."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        if idempotency_key:
            existing = await self.itinerary_repo.get_by_idempotency_key(trip_id, idempotency_key)
            if existing is not None:
                return self._itinerary_to_response(existing)

        active = await self.itinerary_repo.get_active_for_trip(trip_id, for_update=True)
        if (
            expected_active_version_number is not None
            and active is not None
            and active.version_number != expected_active_version_number
        ):
            raise VersionConflictError(
                f"Active itinerary version changed to v{active.version_number} "
                f"(expected v{expected_active_version_number}).",
                details={
                    "expected_version": expected_active_version_number,
                    "current_head_version": active.version_number,
                    "current_head_id": str(active.id),
                },
            )

        source = await self.itinerary_repo.get_by_id(source_itinerary_id, trip_id=trip_id)
        if source is None:
            raise ItineraryNotFoundError(
                f"Historical itinerary version {source_itinerary_id} not found"
            )

        source_snap = snapshot_from_itinerary(source)
        stats: dict[str, int] = {}
        parent_num = source.version_number
        if active is not None:
            parent_num = active.version_number
            diff, _, _, _ = compare_snapshots(snapshot_from_itinerary(active), source_snap)
            stats = compute_change_stats(diff)

        restored = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=source_snap,
            status=ItineraryStatus.DRAFT,
            version_summary=f"Restored v{source.version_number} content onto v{parent_num}",
            source_type=CheckpointSourceType.RESTORATION,
            source_version_id=source.id,
            parent_version_number=parent_num,
            change_stats=stats,
            idempotency_key=idempotency_key,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, restored.version_number)
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            restored.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def finalize_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> ItineraryResponse:
        """Atomically finalize active HEAD without creating a new content version."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        if expected_version_number is not None and (
            itinerary.version_number != expected_version_number
        ):
            active = await self.itinerary_repo.get_active_for_trip(trip_id, for_update=True)
            raise VersionConflictError(
                f"Expected version v{expected_version_number}, found v{itinerary.version_number}.",
                details={
                    "expected_version": expected_version_number,
                    "current_head_version": (
                        active.version_number if active else itinerary.version_number
                    ),
                    "current_head_id": str(active.id if active else itinerary.id),
                },
            )
        if not itinerary.is_active:
            raise InvalidStateTransitionError(
                "Only the current itinerary version can be finalized."
            )
        if itinerary.status == ItineraryStatus.FINALIZED:
            # Idempotent re-finalization returns the same HEAD without bumping version.
            return self._itinerary_to_response(itinerary)
        if itinerary.status not in {ItineraryStatus.DRAFT, ItineraryStatus.REOPENED}:
            raise InvalidStateTransitionError(
                f"Cannot finalize itinerary from status '{itinerary.status.value}'."
            )

        reloaded = await self.itinerary_repo.mark_head_finalized(trip, itinerary)
        await self.session.commit()
        final_reloaded = await self.itinerary_repo.get_by_id(
            reloaded.id, trip_id=trip_id, populate_existing=True
        )
        assert final_reloaded is not None
        return self._itinerary_to_response(final_reloaded)

    async def reopen_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> ItineraryResponse:
        """Reopen a Finalized HEAD cleanly into an editable Reopened Draft state."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        if expected_version_number is not None and (
            itinerary.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Expected version v{expected_version_number}, found v{itinerary.version_number}.",
                details={
                    "expected_version": expected_version_number,
                    "current_head_version": itinerary.version_number,
                    "current_head_id": str(itinerary.id),
                },
            )
        if not itinerary.is_active:
            raise InvalidStateTransitionError("Only the current itinerary version can be reopened.")
        if itinerary.status != ItineraryStatus.FINALIZED:
            raise InvalidStateTransitionError(
                f"Cannot reopen itinerary in status '{itinerary.status.value}'. "
                "Only finalized itineraries can be reopened."
            )

        reloaded = await self.itinerary_repo.mark_head_reopened(trip, itinerary)
        await self.session.commit()
        final_reloaded = await self.itinerary_repo.get_by_id(
            reloaded.id, trip_id=trip_id, populate_existing=True
        )
        assert final_reloaded is not None
        return self._itinerary_to_response(final_reloaded)

    async def get_publication_status(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> PublicationStatusResponse:
        """Report authoritative HEAD and official finalized/published state for a trip."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id)
        head = await self.itinerary_repo.get_active_for_trip(trip_id)
        official: Itinerary | None = None
        if trip.finalized_itinerary_id:
            official = await self.itinerary_repo.get_by_id(
                trip.finalized_itinerary_id, trip_id=trip_id
            )
        elif trip.published_itinerary_id:
            official = await self.itinerary_repo.get_by_id(
                trip.published_itinerary_id, trip_id=trip_id
            )

        is_head_finalized = bool(head and head.status == ItineraryStatus.FINALIZED)
        has_unpublished_changes = bool(
            head is not None and official is not None and head.id != official.id
        )
        return PublicationStatusResponse(
            trip_id=trip.id,
            head_itinerary_id=head.id if head else None,
            head_version_number=head.version_number if head else None,
            head_status=head.status if head else None,
            is_head_finalized=is_head_finalized,
            official_itinerary_id=official.id if official else None,
            official_version_number=official.version_number if official else None,
            official_finalized_at=official.finalized_at if official else None,
            has_unpublished_draft_changes=has_unpublished_changes,
        )

    async def export_itinerary_version(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
    ) -> ItineraryExportResponse:
        """Export an exact version-stamped itinerary snapshot."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        resp = self._itinerary_to_response(itinerary)
        return ItineraryExportResponse(
            exported_at=utcnow(),
            trip_id=itinerary.trip_id,
            itinerary_id=itinerary.id,
            version_number=itinerary.version_number,
            source_type=itinerary.source_type or CheckpointSourceType.INITIAL_GENERATION,
            is_head=resp.is_head,
            is_currently_finalized=resp.is_currently_finalized,
            was_ever_finalized=resp.was_ever_finalized,
            parent_version_number=itinerary.parent_version_number,
            version_summary=itinerary.version_summary,
            itinerary=resp,
        )

    # ------------------------------------------------------------------------
    # Manual Editing (Routes through Shared Domain Engine)
    # ------------------------------------------------------------------------

    async def get_day(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
    ) -> ItineraryDayDetailResponse:
        """Get details for a single itinerary day."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        day = await self.itinerary_repo.get_day_by_number(itinerary_id, day_number)
        if day is None:
            raise ItineraryDayNotFoundError(
                f"Day {day_number} not found for itinerary {itinerary_id}"
            )

        return ItineraryDayDetailResponse(**self._day_to_response(day).model_dump())

    async def update_day(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        payload: DayUpdateRequest,
    ) -> ItineraryDayDetailResponse:
        """Edit day title, date, description, or notes."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.UPDATE_DAY,
            day_number=day_number,
            day_title=payload.title,
            day_date=payload.date,
            day_description=payload.description,
            day_notes=payload.notes,
        )
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Manual day update"
        )
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        day = next(d for d in reloaded.days if d.day_number == day_number)
        return ItineraryDayDetailResponse(**self._day_to_response(day).model_dump())

    async def add_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        payload: ActivityCreateRequest,
    ) -> ItineraryActivityResponse:
        """Add an activity with unified domain validation and budget recalculation."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.ADD_ACTIVITY,
            day_number=day_number,
            title=payload.title,
            description=payload.description,
            activity_type=payload.activity_type,
            start_time=payload.start_time,
            end_time=payload.end_time,
            duration_minutes=payload.duration_minutes,
            location_name=payload.location_name,
            location_address=payload.location_address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            cost_amount=payload.cost_amount,
            currency=payload.currency,
            source_evidence_ids=payload.source_evidence_ids,
            is_custom=payload.is_custom,
            is_must_visit=payload.is_must_visit,
            metadata=payload.metadata,
        )
        before_ids = {a.id for d in itinerary.days for a in d.activities}
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Added activity"
        )
        created_act_id = next(
            (a.id for d in updated.days for a in d.activities if a.id not in before_ids),
            None,
        )
        assert created_act_id is not None
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        created_act = next(a for d in reloaded.days for a in d.activities if a.id == created_act_id)
        return self._activity_to_response(created_act)

    async def update_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        payload: ActivityUpdateRequest,
    ) -> ItineraryActivityResponse:
        """Edit an activity with field-level manual protection and budget sync."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.UPDATE_ACTIVITY,
            activity_id=activity_id,
            target_day_number=payload.day_number,
            title=payload.title,
            description=payload.description,
            activity_type=payload.activity_type,
            start_time=payload.start_time,
            end_time=payload.end_time,
            duration_minutes=payload.duration_minutes,
            location_name=payload.location_name,
            location_address=payload.location_address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            cost_amount=payload.cost_amount,
            currency=payload.currency,
            source_evidence_ids=payload.source_evidence_ids,
            is_custom=payload.is_custom,
            is_must_visit=payload.is_must_visit,
            metadata=payload.metadata,
        )
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Edited activity"
        )
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        act = next(
            (a for d in reloaded.days for a in d.activities if a.id == activity_id),
            None,
        )
        if act is None:
            raise ItineraryActivityNotFoundError(f"Activity {activity_id} not found")
        return self._activity_to_response(act)

    async def delete_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> None:
        """Remove an activity from an itinerary and recalculate schedule & budget."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.REMOVE_ACTIVITY,
            activity_id=activity_id,
        )
        await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Removed activity"
        )
        await self.session.commit()

    async def move_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        payload: ActivityMoveRequest,
    ) -> ItineraryResponse:
        """Move an activity to another day (or position) and recalculate transit & budget."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.MOVE_ACTIVITY,
            activity_id=activity_id,
            target_day_number=payload.target_day_number,
            target_order_index=payload.target_order_index,
        )
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Moved activity"
        )
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def reorder_activities(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        activity_ids: list[uuid.UUID],
        *,
        expected_version_number: int | None = None,
    ) -> list[ItineraryActivityResponse]:
        """Reorder activities within an itinerary day and recalculate transit times."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.REORDER_ACTIVITIES,
            day_number=day_number,
            ordered_activity_ids=activity_ids,
        )
        try:
            updated = await self._apply_manual_ops_to_itinerary(
                trip=trip,
                itinerary=itinerary,
                operations=[op],
                summary_prefix="Reordered activities",
            )
        except AppError as exc:
            if "do not match activities" in exc.message:
                raise AppError(
                    "Provided activity IDs do not match the activities in this day",
                    code="invalid_activity_ids",
                ) from exc
            raise
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        day = next(d for d in reloaded.days if d.day_number == day_number)
        return [self._activity_to_response(act) for act in day.activities]

    # ------------------------------------------------------------------------
    # AI Conversational Proposals, Preview, Approval, Rejection, Revision
    # ------------------------------------------------------------------------

    async def create_ai_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        prompt: str,
        history: list[dict[str, str]] | None = None,
        expected_version_number: int | None = None,
        revision_feedback: str | None = None,
        previous_explanation: str | None = None,
    ) -> ItineraryEditProposalResponse:
        """Generate a validated, non-mutating AI change proposal preview."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id)
        active = await self.itinerary_repo.get_active_for_trip(trip_id)
        if active is None:
            raise ItineraryNotFoundError("Generate an itinerary before requesting AI edits.")
        if expected_version_number is not None and (
            active.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Itinerary changed to v{active.version_number} "
                f"(expected v{expected_version_number}).",
                details={
                    "expected_version": expected_version_number,
                    "current_head_version": active.version_number,
                    "current_head_id": str(active.id),
                },
            )
        if not active.is_active:
            raise InvalidStateTransitionError(
                "Only the current itinerary version can receive AI edit proposals."
            )

        research_data = await self._load_latest_research_data(trip_id)
        snap = snapshot_from_itinerary(active)

        ident = coerce_identity(guest_session_id)
        owner_user_id = (
            trip.owner_user_id
            if (ident.is_authenticated and trip.owner_user_id == ident.user_id)
            else None
        )
        proposal_router: LLMRouter | None = None
        active_editor = self.editor_agent
        groq_source = "admin"
        resolver = ProviderCredentialResolver(self.session, self.settings)

        editor_provider = getattr(self.editor_agent, "provider", None)
        if self.editor_agent is None or (
            isinstance(self.editor_agent, ItineraryEditorAgent)
            and (editor_provider is None or isinstance(editor_provider, LLMRouter))
        ):
            try:
                resolved = await resolver.resolve_provider("groq", user_id=owner_user_id)
                groq_source = resolved.credential_source
                proposal_router = resolver.build_llm_router(resolved)
                active_editor = ItineraryEditorAgent(proposal_router)
            except CredentialEncryptionError as exc:
                raise LLMProviderError(
                    "Your saved Groq API key could not be unlocked. "
                    "Please update or remove it in AI Provider Settings.",
                    code="user_groq_invalid",
                ) from exc

        if active_editor is None:
            raise AIProviderNotConfiguredError()

        try:
            explanation, operations = await active_editor.propose(
                snapshot=snap,
                requirements=trip.requirements or {},
                research_data=research_data,
                user_request=prompt,
                history=history,
                revision_feedback=revision_feedback,
                previous_explanation=previous_explanation,
            )
        except LLMProviderFailure as exc:
            if groq_source == "user" and owner_user_id is not None:
                await resolver.mark_user_credential_failure(
                    user_id=owner_user_id,
                    provider="groq",
                    error=exc,
                )
                await self.session.commit()
                if exc.category is LLMErrorCategory.AUTH:
                    raise LLMProviderError(
                        "Your configured Groq API key was rejected. "
                        "Update or remove it in AI Provider Settings.",
                        code="user_groq_auth_failed",
                    ) from exc
                if exc.daily_quota:
                    raise LLMProviderError(
                        "Your configured Groq API key exceeded its daily quota. "
                        "Update it in AI Provider Settings or wait for the reset.",
                        code="user_groq_quota_exceeded",
                    ) from exc
            raise
        finally:
            if proposal_router is not None:
                await proposal_router.aclose()

        return await self.build_and_store_proposal(
            trip=trip,
            active=active,
            user_request=prompt,
            explanation=explanation,
            operations=operations,
            research_data=research_data,
        )

    async def build_and_store_proposal(
        self,
        *,
        trip: Trip,
        active: Itinerary,
        user_request: str,
        explanation: str,
        operations: list[EditOperationSchema],
        research_data: dict[str, Any] | None = None,
    ) -> ItineraryEditProposalResponse:
        """Validate operations against active HEAD and persist a Pending preview proposal."""
        if not active.is_active:
            raise InvalidStateTransitionError(
                f"Version {active.version_number} is historical and cannot receive proposals."
            )
        if research_data is None:
            research_data = await self._load_latest_research_data(trip.id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        snap = snapshot_from_itinerary(active)
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=constraints.budget_currency or snap.currency,
            payloads=(research_data, snap),
            destination=constraints.destination,
        )

        outcome = apply_operations_to_snapshot(
            snap,
            operations,
            respect_manual_edits=True,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
            fx_rates=fx_rates,
        )

        # Mark older pending proposals superseded cleanly before creating the new preview
        await self.proposal_repo.supersede_pending(trip.id)
        proposal = await self.proposal_repo.create(
            trip_id=trip.id,
            base_itinerary_id=active.id,
            base_version_number=active.version_number,
            user_request=user_request,
            operations=[op.model_dump(mode="json", exclude_none=True) for op in operations],
            affected_days=outcome.affected_days,
            explanation=explanation,
            preview_diff=outcome.preview_diff.model_dump(mode="json"),
            budget_impact=outcome.budget_impact.model_dump(mode="json"),
            travel_time_impact=outcome.travel_time_impact.model_dump(mode="json"),
            validation_results=outcome.validation_summary.model_dump(mode="json"),
            manual_conflicts=[c.model_dump(mode="json") for c in outcome.manual_conflicts],
        )
        await self.session.commit()
        await self.session.refresh(proposal)
        return self._proposal_to_response(proposal)

    async def list_proposals(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> list[ItineraryEditProposalResponse]:
        await self._ensure_trip_access(trip_id, guest_session_id)
        proposals = await self.proposal_repo.list_for_trip(trip_id)
        return [self._proposal_to_response(p) for p in proposals]

    async def get_latest_pending_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> ItineraryEditProposalResponse | None:
        await self._ensure_trip_access(trip_id, guest_session_id)
        proposal = await self.proposal_repo.get_latest_pending(trip_id)
        return self._proposal_to_response(proposal) if proposal else None

    async def approve_proposal_outcome(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
        conflict_resolutions: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[ItineraryResponse, ItineraryEditProposalResponse, bool]:
        """Atomically approve a Pending AI proposal with idempotent retry and conflict support."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        proposal = await self.proposal_repo.get_by_id(proposal_id, trip_id, for_update=True)
        if proposal is None:
            raise ProposalNotFoundError(f"Proposal {proposal_id} not found")

        # Idempotent replay if the same proposal was already approved previously.
        if proposal.status == ProposalStatus.APPROVED:
            if proposal.resulting_itinerary_id is not None:
                resulting = await self.itinerary_repo.get_by_id(
                    proposal.resulting_itinerary_id, trip_id=trip_id, populate_existing=True
                )
                if resulting is not None:
                    return (
                        self._itinerary_to_response(resulting),
                        self._proposal_to_response(proposal),
                        False,
                    )
            active_now = await self.itinerary_repo.get_active_for_trip(trip_id)
            assert active_now is not None
            return (
                self._itinerary_to_response(active_now),
                self._proposal_to_response(proposal),
                False,
            )

        active = await self.itinerary_repo.get_active_for_trip(trip_id, for_update=True)
        if active is None:
            raise ItineraryNotFoundError("No active itinerary found for this trip.")

        if proposal.status in {ProposalStatus.EXPIRED, ProposalStatus.SUPERSEDED}:
            raise StaleProposalError(
                f"This proposal was created for version v{proposal.base_version_number} "
                f"and is now {proposal.status.value} "
                f"(current version is v{active.version_number}). "
                "Ask AI to regenerate against the latest version before applying.",
                details={
                    "proposal_base_version": proposal.base_version_number,
                    "current_head_version": active.version_number,
                    "current_head_id": str(active.id),
                },
            )
        if proposal.status != ProposalStatus.PENDING:
            raise InvalidStateTransitionError(
                f"Proposal has already been {proposal.status.value} and cannot be applied."
            )

        if expected_version_number is not None and active.version_number != expected_version_number:
            raise VersionConflictError(
                f"Active itinerary changed to v{active.version_number} "
                f"(expected v{expected_version_number}).",
                details={
                    "expected_version": expected_version_number,
                    "current_head_version": active.version_number,
                    "current_head_id": str(active.id),
                },
            )

        # Approving against a Draft, Reopened, or Finalized HEAD creates a new Draft HEAD
        # without ever mutating the previous HEAD snapshot.

        # Stale proposal check: detect base itinerary / version mismatch before applying!
        if (
            active.id != proposal.base_itinerary_id
            or active.version_number != proposal.base_version_number
        ):
            proposal.status = ProposalStatus.EXPIRED
            proposal.decided_at = utcnow()
            await self.session.commit()
            raise StaleProposalError(
                f"This proposal was created for version v{proposal.base_version_number}, "
                f"but the current version is now v{active.version_number}. "
                "Ask AI to revise the proposal against the latest itinerary before applying.",
                details={
                    "proposal_base_version": proposal.base_version_number,
                    "current_head_version": active.version_number,
                    "current_head_id": str(active.id),
                },
            )

        ops = [EditOperationSchema(**raw) for raw in (proposal.operations or [])]
        research_data = await self._load_latest_research_data(trip_id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        active_snap = snapshot_from_itinerary(active)
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=constraints.budget_currency or active_snap.currency,
            payloads=(research_data, active_snap),
            destination=constraints.destination,
        )
        outcome = apply_operations_to_snapshot(
            active_snap,
            ops,
            respect_manual_edits=True,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
            conflict_resolutions=conflict_resolutions,
            fx_rates=fx_rates,
        )

        # No-op check: approving an effective no-op does not create an unnecessary version.
        if not has_meaningful_content_change(outcome.before, outcome.after):
            proposal.status = ProposalStatus.APPROVED
            proposal.resulting_itinerary_id = active.id
            proposal.decided_at = utcnow()
            await self.session.commit()
            await self.session.refresh(proposal)
            return self._itinerary_to_response(active), self._proposal_to_response(proposal), False

        next_status = ItineraryStatus.DRAFT
        summary = f"AI edit (from v{active.version_number}): {outcome.summary_text}"[:500]
        new_version = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=outcome.after,
            status=next_status,
            version_summary=summary,
            source_type=CheckpointSourceType.AI_APPROVAL,
            source_version_id=active.id,
            parent_version_number=active.version_number,
            change_stats=compute_change_stats(outcome.preview_diff),
            idempotency_key=idempotency_key,
        )

        proposal.status = ProposalStatus.APPROVED
        proposal.resulting_itinerary_id = new_version.id
        proposal.decided_at = utcnow()
        await self.session.commit()
        reloaded_ver = await self.itinerary_repo.get_by_id(
            new_version.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded_ver is not None
        await self.session.refresh(proposal)
        return (
            self._itinerary_to_response(reloaded_ver),
            self._proposal_to_response(proposal),
            True,
        )

    async def approve_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
        conflict_resolutions: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[ItineraryResponse, ItineraryEditProposalResponse]:
        """Approve a proposal and return `(itinerary, proposal)` for compatibility."""
        itinerary, proposal, _ = await self.approve_proposal_outcome(
            trip_id,
            guest_session_id,
            proposal_id,
            expected_version_number=expected_version_number,
            conflict_resolutions=conflict_resolutions,
            idempotency_key=idempotency_key,
        )
        return itinerary, proposal

    async def reject_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
    ) -> ItineraryEditProposalResponse:
        """Reject a Pending proposal without modifying the active itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        proposal = await self.proposal_repo.get_by_id(proposal_id, trip_id, for_update=True)
        if proposal is None:
            raise ProposalNotFoundError(f"Proposal {proposal_id} not found")
        if proposal.status not in {ProposalStatus.PENDING, ProposalStatus.EXPIRED}:
            raise InvalidStateTransitionError(
                f"Proposal is already {proposal.status.value} and cannot be rejected."
            )
        proposal.status = ProposalStatus.REJECTED
        proposal.decided_at = utcnow()
        await self.session.commit()
        await self.session.refresh(proposal)
        return self._proposal_to_response(proposal)

    async def revise_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
        *,
        feedback: str,
        history: list[dict[str, str]] | None = None,
    ) -> ItineraryEditProposalResponse:
        """Ask AI to regenerate/revise a proposal against the latest active itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        existing = await self.proposal_repo.get_by_id(proposal_id, trip_id)
        if existing is None:
            raise ProposalNotFoundError(f"Proposal {proposal_id} not found")
        if existing.status in {ProposalStatus.APPROVED, ProposalStatus.REJECTED}:
            raise InvalidStateTransitionError(
                f"Cannot revise a proposal that was already {existing.status.value}."
            )

        return await self.create_ai_proposal(
            trip_id,
            guest_session_id,
            prompt=existing.user_request,
            history=history,
            revision_feedback=feedback,
            previous_explanation=existing.explanation,
        )

    # ------------------------------------------------------------------------
    # Background Generation Jobs (Preserved from Task 5.2 / 5.3)
    # ------------------------------------------------------------------------

    def _job_to_response(self, job: ItineraryGenerationJob) -> ItineraryJobResponse:
        shortlist_items = [
            AttractionCandidateResponse(**item) if isinstance(item, dict) else item
            for item in (job.shortlist or [])
        ]
        return ItineraryJobResponse(
            id=job.id,
            trip_id=job.trip_id,
            status=job.status,
            itinerary_id=job.itinerary_id,
            shortlist=shortlist_items,
            user_selections=job.user_selections or {},
            last_error=job.last_error,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    async def start_generation_job(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID | RequestIdentity,
        *,
        confirmed_destinations: list[str] | None = None,
        destination_scope_mode: str | None = None,
        allow_broad_itinerary: bool = False,
    ) -> ItineraryJobResponse:
        trip = await self._ensure_trip_access(trip_id, guest_session_id)
        active_job = await self.job_repo.get_active_for_trip(trip_id)
        if active_job is not None:
            return self._job_to_response(active_job)

        requirements = TripRequirements.model_validate(trip.requirements or {})
        if req_service.missing_required_fields(requirements):
            raise InvalidStateTransitionError(
                "Complete all required trip details before generating an itinerary."
            )
        if trip.status in {TripStatus.COLLECTING, TripStatus.AWAITING_CONFIRMATION}:
            raise InvalidStateTransitionError(
                "Confirm your trip details before generating an itinerary."
            )
        research_data = await self._load_latest_research_data(trip_id)
        if not research_data:
            raise InvalidStateTransitionError(
                "Complete destination research before generating an itinerary."
            )
        has_places = bool(
            research_data.get("attractions")
            or research_data.get("local_experiences")
            or research_data.get("day_trips")
        )
        if not has_places:
            raise InvalidStateTransitionError(
                "Destination research does not contain enough grounded attractions, "
                "local experiences, or day trips yet. Retry research before generating "
                "an itinerary."
            )

        effective_mode = destination_scope_mode or (
            "country_wide" if allow_broad_itinerary else None
        )
        if confirmed_destinations is not None or effective_mode is not None:
            patch_dict: dict[str, Any] = {}
            if confirmed_destinations is not None:
                patch_dict["confirmed_destinations"] = confirmed_destinations
            if effective_mode is not None:
                patch_dict["destination_scope_mode"] = effective_mode
            requirements = req_service.merge_requirements(requirements, patch_dict)
            trip.requirements = requirements.model_dump(mode="json")

        scope = resolve_destination_scope(
            requirements.destination or "",
            confirmed_destinations=requirements.confirmed_destinations,
            scope_mode=requirements.destination_scope_mode,
            research_data=research_data,
        )
        if scope.requires_specificity:
            raise InvalidStateTransitionError(
                scope.specificity_message
                or (
                    "Please confirm one or more cities/regions, or choose a country-wide "
                    "itinerary before generating."
                ),
                code="destination_specificity_required",
                details={
                    "destination": (
                        scope.primary.model_dump(mode="json") if scope.primary else None
                    ),
                    "suggested_destinations": [
                        item.model_dump(mode="json") for item in scope.suggested_locations
                    ],
                    "scope_mode": scope.scope_mode,
                },
            )

        job = await self.job_repo.create(trip_id=trip_id)
        await self.session.commit()
        await self.session.refresh(job)
        return self._job_to_response(job)

    async def get_latest_job(
        self, trip_id: uuid.UUID, guest_session_id: uuid.UUID
    ) -> ItineraryJobResponse | None:
        await self._ensure_trip_access(trip_id, guest_session_id)
        job = await self.job_repo.get_latest_for_trip(trip_id)
        if job is None:
            return None
        return self._job_to_response(job)

    async def submit_attraction_review(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        job_id: uuid.UUID,
        selections: dict[str, str],
    ) -> ItineraryJobResponse:
        await self._ensure_trip_access(trip_id, guest_session_id)
        job = await self.job_repo.submit_review(
            job_id=job_id,
            trip_id=trip_id,
            user_selections=selections,
        )
        if job is None:
            raise AppError(
                "Generation job not found or not in awaiting review state",
                code="job_not_awaiting_review",
            )
        await self.session.commit()
        await self.session.refresh(job)
        return self._job_to_response(job)
