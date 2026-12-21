'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  BookmarkPlus,
  CalendarDays,
  Car,
  CheckCircle2,
  Clock,
  Compass,
  Edit2,
  FileDown,
  History,
  Lock,
  MapPin,
  Plus,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Tag,
  Trash2,
  Unlock,
  Wallet,
} from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from '@/components/ui/item';
import { Spinner } from '@/components/ui/spinner';
import {
  activityTypeLabel,
  formatActivityDuration,
  formatActivityTime,
  mapItineraryProposalResponse,
  mapItineraryResponse,
  mapVersionSummary,
} from '@/features/trip-creation/services/itinerary-mapping';
import {
  notifyCheckpointSaved,
  notifyCheckpointSaveFailed,
  notifyItineraryGenerationStarted,
  notifyItineraryGenerationStartFailed,
  notifyProposalApproved,
  notifyProposalApproveFailed,
  notifyVersionFinalizationChanged,
  notifyVersionFinalizationFailed,
  notifyVersionRestored,
  notifyVersionRestoreFailed,
  observeItineraryJob,
} from '@/features/trip-creation/services/operation-notifications';
import {
  formatResearchMoney,
  googleImagesSearchUrl,
  researchViewState,
} from '@/features/trip-creation/services/research-mapping';
import {
  buildSourceContext,
  EntityCitations,
  type SourceContext,
} from './inline-citation';
import {
  approveItineraryProposal,
  createItineraryProposal,
  downloadTripPdf,
  finalizeItinerary,
  getActiveItinerary,
  getItineraryPublicationStatus,
  getLatestItineraryJob,
  getLatestItineraryProposal,
  listItineraryVersions,
  rejectItineraryProposal,
  reopenItinerary,
  restoreItineraryVersion,
  reviseItineraryProposal,
  saveItineraryCheckpoint,
  startItineraryGeneration,
  submitAttractionReview,
  triggerBrowserFileDownload,
  TripApiError,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import { notify } from '@/lib/notifications';
import type {
  NormalizedLocation,
  ResearchState,
} from '@/features/trip-creation/types';
import type {
  ApiEditOperation,
  ApiPublicationStatus,
  ConflictResolutionDecision,
  Itinerary,
  ItineraryActivity,
  ItineraryEditProposal,
  ItineraryJob,
  ItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';
import { AttractionReviewCard } from './attraction-review-card';
import { EntityImage, ExternalLinksBar } from './entity-image';
import {
  ActivityEditorDialog,
  DayEditorDialog,
  type ActivityFormPayload,
} from './itinerary-activity-dialog';
import { ItineraryProposalCard } from './itinerary-proposal-card';
import {
  ItineraryVersionDialog,
  itineraryStatusLabel,
} from './itinerary-version-dialog';

interface ItineraryViewProps {
  tripId: string | null;
  guestSessionId: string | null;
  isAuthenticated?: boolean;
  research: ResearchState;
  loading?: boolean;
  activeProposal?: ItineraryEditProposal | null;
  isApplyingProposal?: boolean;
  isRejectingProposal?: boolean;
  isRevisingProposal?: boolean;
  itineraryVersionKey?: number;
  initialItinerary?: Itinerary | null;
  onProposalCreated?: (proposal: ItineraryEditProposal) => void;
  onApproveProposal?: (
    proposalId: string,
    conflictResolutions?: Record<string, ConflictResolutionDecision>,
    idempotencyKey?: string
  ) => void | Promise<void>;
  onRejectProposal?: (proposalId: string) => void | Promise<void>;
  onReviseProposal?: (
    proposalId: string,
    feedback: string
  ) => void | Promise<void>;
  onItineraryChanged?: () => void;
  onGoToChat: () => void;
}

const ACTIVE_JOB_STATUSES = new Set([
  'queued',
  'researching',
  'selecting_attractions',
  'scheduling',
  'validating',
]);

function cloneItinerary(it: Itinerary): Itinerary {
  return structuredClone(it);
}

export type RegenerateAction = 'blocked' | 'confirm' | 'start';

export function resolveRegenerateAction(params: {
  isStartingJob: boolean;
  isJobRunning: boolean;
  pendingOpsCount: number;
}): RegenerateAction {
  if (params.isStartingJob || params.isJobRunning) {
    return 'blocked';
  }
  if (params.pendingOpsCount > 0) {
    return 'confirm';
  }
  return 'start';
}

export function ItineraryView({
  tripId,
  guestSessionId,
  isAuthenticated = false,
  research,
  loading,
  activeProposal,
  isApplyingProposal = false,
  isRejectingProposal = false,
  isRevisingProposal = false,
  itineraryVersionKey = 0,
  initialItinerary = null,
  onProposalCreated,
  onApproveProposal,
  onRejectProposal,
  onReviseProposal,
  onItineraryChanged,
  onGoToChat,
}: ItineraryViewProps) {
  const { hasResult } = researchViewState(research);
  const destination = research.result?.destination || 'your destination';

  const [itinerary, setItinerary] = useState<Itinerary | null>(initialItinerary);
  const [draftItinerary, setDraftItinerary] = useState<Itinerary | null>(
    initialItinerary
  );
  const [pendingOps, setPendingOps] = useState<
    Array<{ op: ApiEditOperation; tempId?: string }>
  >([]);
  const [pendingSaveKey, setPendingSaveKey] = useState<string>('');
  const [isEditingWorkingCopy, setIsEditingWorkingCopy] = useState(false);

  const [versions, setVersions] = useState<ItineraryVersionSummary[]>([]);
  const [publicationStatus, setPublicationStatus] =
    useState<ApiPublicationStatus | null>(null);
  const [localProposal, setLocalProposal] =
    useState<ItineraryEditProposal | null>(null);
  const hasAuthIdentity = Boolean(isAuthenticated || guestSessionId);
  const [job, setJob] = useState<ItineraryJob | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(
    initialItinerary ? false : Boolean(tripId && hasAuthIdentity)
  );
  const [isStartingJob, setIsStartingJob] = useState<boolean>(false);
  const [isSubmittingReview, setIsSubmittingReview] = useState<boolean>(false);
  const [specificityRequired, setSpecificityRequired] = useState<boolean>(false);
  const [specificityMessage, setSpecificityMessage] = useState<string | null>(
    null
  );
  const [specificitySuggestions, setSpecificitySuggestions] = useState<
    NormalizedLocation[]
  >([]);
  const [selectedCities, setSelectedCities] = useState<string[]>([]);
  const [customCitiesInput, setCustomCitiesInput] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);
  const [selectedDayNumber, setSelectedDayNumber] = useState<number>(1);
  const [reloadKey, setReloadKey] = useState<number>(0);

  // Lifecycle & version history controls
  const [historyOpen, setHistoryOpen] = useState(false);
  const [isTogglingLifecycle, setIsTogglingLifecycle] = useState(false);
  const [isCheckpointing, setIsCheckpointing] = useState(false);
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [regenerateConfirmOpen, setRegenerateConfirmOpen] = useState(false);
  const startingJobRef = useRef(false);

  // Conversational AI edit prompt bar
  const [aiEditPrompt, setAiEditPrompt] = useState('');
  const [isCreatingProposal, setIsCreatingProposal] = useState(false);
  const [localBusyProposalAction, setLocalBusyProposalAction] = useState<
    'approve' | 'reject' | 'revise' | null
  >(null);

  // Manual activity / day dialogs
  const [activityDialogMode, setActivityDialogMode] = useState<
    'create' | 'edit' | null
  >(null);
  const [editingActivity, setEditingActivity] =
    useState<ItineraryActivity | null>(null);
  const [editingDayOpen, setEditingDayOpen] = useState(false);

  const displayedProposal =
    activeProposal !== undefined ? activeProposal : localProposal;

  const workingItinerary = draftItinerary ?? itinerary;
  const itinerarySourceContext = useMemo(
    () => buildSourceContext(workingItinerary?.sources ?? []),
    [workingItinerary?.sources]
  );
  const hasUnsavedChanges = pendingOps.length > 0;

  const triggerReload = useCallback(() => {
    setReloadKey((prev) => prev + 1);
    onItineraryChanged?.();
  }, [onItineraryChanged]);

  const handleRetry = useCallback(() => {
    setIsLoading(true);
    setError(null);
    setReloadKey((prev) => prev + 1);
  }, []);

  useEffect(() => {
    if (!tripId || !hasAuthIdentity) {
      return;
    }
    let cancelled = false;

    const load = async () => {
      try {
        const [itinData, jobData, versionsData, pubData, latestProposal] =
          await Promise.all([
            getActiveItinerary(tripId, guestSessionId),
            getLatestItineraryJob(tripId, guestSessionId).catch(() => null),
            listItineraryVersions(tripId, guestSessionId).catch(() => []),
            getItineraryPublicationStatus(tripId, guestSessionId).catch(
              () => null
            ),
            activeProposal === undefined
              ? getLatestItineraryProposal(tripId, guestSessionId).catch(
                  () => null
                )
              : Promise.resolve(null),
          ]);

        if (cancelled) return;

        if (itinData) {
          const mapped = mapItineraryResponse(itinData);
          setItinerary(mapped);
          setDraftItinerary(mapped);
          setPendingOps([]);
          setPendingSaveKey('');
          setIsEditingWorkingCopy(false);
          if (mapped.days.length > 0) {
            setSelectedDayNumber((prev) =>
              mapped.days.some((d) => d.dayNumber === prev)
                ? prev
                : mapped.days[0].dayNumber
            );
          }
        } else {
          setItinerary(null);
          setDraftItinerary(null);
        }

        setVersions(versionsData.map(mapVersionSummary));
        setPublicationStatus(pubData);
        if (activeProposal === undefined) {
          setLocalProposal(
            latestProposal ? mapItineraryProposalResponse(latestProposal) : null
          );
        }
        setJob(jobData);
        observeItineraryJob(tripId, jobData);
      } catch (err) {
        if (!cancelled) {
          setError(userFacingApiError(err));
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
  }, [
    tripId,
    guestSessionId,
    hasAuthIdentity,
    reloadKey,
    itineraryVersionKey,
    activeProposal,
  ]);

  const jobStatus = job?.status;

  useEffect(() => {
    if (
      !tripId ||
      !hasAuthIdentity ||
      !jobStatus ||
      !ACTIVE_JOB_STATUSES.has(jobStatus)
    ) {
      return;
    }

    let isPolling = true;
    const interval = setInterval(async () => {
      if (!isPolling) return;
      try {
        const latestJob = await getLatestItineraryJob(tripId, guestSessionId);
        if (!isPolling || !latestJob) return;

        setJob(latestJob);
        observeItineraryJob(tripId, latestJob);

        if (latestJob.status === 'completed') {
          const [newItin, newVersions, pubData] = await Promise.all([
            getActiveItinerary(tripId, guestSessionId),
            listItineraryVersions(tripId, guestSessionId).catch(() => []),
            getItineraryPublicationStatus(tripId, guestSessionId).catch(
              () => null
            ),
          ]);
          if (!isPolling) return;
          if (newItin) {
            const mapped = mapItineraryResponse(newItin);
            setItinerary(mapped);
            setDraftItinerary(mapped);
            setPendingOps([]);
            if (mapped.days.length > 0) {
              setSelectedDayNumber(mapped.days[0].dayNumber);
            }
          }
          setVersions(newVersions.map(mapVersionSummary));
          setPublicationStatus(pubData);
          onItineraryChanged?.();
        }
      } catch {
        // Silent poll error; retries on next tick
      }
    }, 2500);

    return () => {
      isPolling = false;
      clearInterval(interval);
    };
  }, [tripId, guestSessionId, hasAuthIdentity, jobStatus, onItineraryChanged]);

  const handleStartGeneration = async (options?: {
    confirmedDestinations?: string[];
    destinationScopeMode?: 'auto' | 'multi_region' | 'country_wide';
    allowBroadItinerary?: boolean;
  }) => {
    if (
      !tripId ||
      !hasAuthIdentity ||
      startingJobRef.current ||
      (job !== null && ACTIVE_JOB_STATUSES.has(job.status))
    ) {
      return;
    }
    startingJobRef.current = true;
    setIsStartingJob(true);
    setError(null);
    try {
      const newJob = await startItineraryGeneration(
        tripId,
        guestSessionId,
        options
      );
      setSpecificityRequired(false);
      setSpecificityMessage(null);
      notifyItineraryGenerationStarted(newJob);
      setJob(newJob);
      // Preserve the active itinerary and any pending edits until the new
      // version is persisted and fetched on job completion.
      if (options?.confirmedDestinations || options?.allowBroadItinerary) {
        onItineraryChanged?.();
      }
    } catch (err) {
      if (
        err instanceof TripApiError &&
        err.code === 'destination_specificity_required'
      ) {
        setSpecificityRequired(true);
        setSpecificityMessage(err.message);
        const rawSuggestions = err.details?.suggested_destinations;
        if (Array.isArray(rawSuggestions)) {
          setSpecificitySuggestions(
            rawSuggestions
              .filter(
                (item): item is Record<string, unknown> =>
                  typeof item === 'object' && item !== null && 'name' in item
              )
              .map((item) => ({
                name: String(item.name ?? ''),
                normalizedName: String(
                  item.normalized_name ?? item.name ?? ''
                ),
                locationType:
                  (item.location_type as NormalizedLocation['locationType']) ??
                  'city',
              }))
          );
        }
      } else {
        notifyItineraryGenerationStartFailed(err);
      }
      setError(userFacingApiError(err));
    } finally {
      startingJobRef.current = false;
      setIsStartingJob(false);
    }
  };

  const handleRegenerateClick = () => {
    const action = resolveRegenerateAction({
      isStartingJob: isStartingJob || startingJobRef.current,
      isJobRunning: Boolean(job && ACTIVE_JOB_STATUSES.has(job.status)),
      pendingOpsCount: pendingOps.length,
    });
    if (action === 'blocked') {
      return;
    }
    if (action === 'confirm') {
      setRegenerateConfirmOpen(true);
      return;
    }
    void handleStartGeneration();
  };

  const suggestedDestinationsList =
    specificitySuggestions.length > 0
      ? specificitySuggestions
      : (research.result?.suggestedDestinations ?? []);
  const needsSpecificityDecision =
    specificityRequired || Boolean(research.result?.requiresDestinationSpecificity);
  const resolvedSpecificityMessage =
    specificityMessage ??
    research.result?.specificityMessage ??
    'This trip uses a broad country or region destination. Confirm specific cities to visit, or generate a country-wide overview itinerary.';

  const toggleSuggestedCity = (cityName: string, checked: boolean) => {
    setSelectedCities((prev) =>
      checked
        ? Array.from(new Set([...prev, cityName]))
        : prev.filter((item) => item !== cityName)
    );
  };

  const handleConfirmCitiesAndGenerate = () => {
    const customList = customCitiesInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const merged = Array.from(new Set([...selectedCities, ...customList]));
    if (merged.length === 0) {
      setError('Select or enter at least one city before continuing.');
      return;
    }
    void handleStartGeneration({ confirmedDestinations: merged });
  };

  const handleReviewSubmit = async (selections: Record<string, string>) => {
    if (!tripId || !hasAuthIdentity || !job) return;
    setIsSubmittingReview(true);
    setError(null);
    try {
      const updatedJob = await submitAttractionReview(
        tripId,
        guestSessionId,
        job.id,
        selections
      );
      setJob(updatedJob);
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsSubmittingReview(false);
    }
  };

  const handleCreateProposal = async () => {
    const trimmed = aiEditPrompt.trim();
    if (!tripId || !hasAuthIdentity || !itinerary || !trimmed) return;
    setIsCreatingProposal(true);
    setError(null);
    try {
      const created = await createItineraryProposal(
        tripId,
        guestSessionId,
        trimmed,
        itinerary.versionNumber
      );
      const mapped = mapItineraryProposalResponse(created);
      setAiEditPrompt('');
      if (onProposalCreated) {
        onProposalCreated(mapped);
      } else {
        setLocalProposal(mapped);
      }
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsCreatingProposal(false);
    }
  };

  const handleProposalApprove = async (
    proposalId: string,
    conflictResolutions?: Record<string, ConflictResolutionDecision>,
    idempotencyKey?: string
  ) => {
    if (onApproveProposal) {
      await onApproveProposal(proposalId, conflictResolutions, idempotencyKey);
      setReloadKey((k) => k + 1);
      return;
    }
    if (!tripId || !hasAuthIdentity) return;
    setLocalBusyProposalAction('approve');
    setError(null);
    try {
      const res = await approveItineraryProposal(
        tripId,
        proposalId,
        guestSessionId,
        itinerary?.versionNumber ?? null,
        conflictResolutions,
        idempotencyKey
      );
      const mapped = mapItineraryResponse(res.itinerary);
      setItinerary(mapped);
      setDraftItinerary(mapped);
      setPendingOps([]);
      setLocalProposal(null);
      notifyProposalApproved(
        proposalId,
        mapped.versionNumber,
        res.checkpoint_created ?? true
      );
      triggerReload();
    } catch (err) {
      notifyProposalApproveFailed(err);
      setError(userFacingApiError(err));
    } finally {
      setLocalBusyProposalAction(null);
    }
  };

  const handleProposalReject = async (proposalId: string) => {
    if (onRejectProposal) {
      await onRejectProposal(proposalId);
      return;
    }
    if (!tripId || !hasAuthIdentity) return;
    setLocalBusyProposalAction('reject');
    setError(null);
    try {
      await rejectItineraryProposal(tripId, proposalId, guestSessionId);
      setLocalProposal(null);
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setLocalBusyProposalAction(null);
    }
  };

  const handleProposalRevise = async (proposalId: string, feedback: string) => {
    if (onReviseProposal) {
      await onReviseProposal(proposalId, feedback);
      return;
    }
    if (!tripId || !hasAuthIdentity) return;
    setLocalBusyProposalAction('revise');
    setError(null);
    try {
      const revised = await reviseItineraryProposal(
        tripId,
        proposalId,
        guestSessionId,
        feedback
      );
      setLocalProposal(mapItineraryProposalResponse(revised));
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setLocalBusyProposalAction(null);
    }
  };

  const queueOperation = (
    op: ApiEditOperation,
    mutateDraft: (draft: Itinerary) => void,
    tempId?: string
  ) => {
    const base = draftItinerary ?? itinerary;
    if (!base) return;
    const next = cloneItinerary(base);
    mutateDraft(next);
    next.activitiesCount = next.days.reduce(
      (sum, d) => sum + d.activities.length,
      0
    );
    setDraftItinerary(next);
    setPendingOps((prev) => [...prev, { op, tempId }]);
    setPendingSaveKey(crypto.randomUUID());
    setSaveNotice(null);
    setError(null);
  };

  const handleSaveCheckpoint = async () => {
    if (!tripId || !hasAuthIdentity || !itinerary) return;
    setIsCheckpointing(true);
    setError(null);
    setSaveNotice(null);
    try {
      const res = await saveItineraryCheckpoint(
        tripId,
        itinerary.id,
        guestSessionId,
        {
          operations: pendingOps.map((entry) => entry.op),
          expected_version_number: itinerary.versionNumber,
          idempotency_key: pendingSaveKey || crypto.randomUUID(),
        }
      );
      const saved = mapItineraryResponse(res.itinerary);
      setItinerary(saved);
      setDraftItinerary(saved);
      setPendingOps([]);
      setPendingSaveKey('');
      setIsEditingWorkingCopy(false);
      notifyCheckpointSaved(saved, res.checkpoint_created, pendingSaveKey);
      if (res.checkpoint_created) {
        triggerReload();
      }
    } catch (err) {
      notifyCheckpointSaveFailed(err);
      if (err instanceof TripApiError && err.status === 409) {
        setError(
          `${userFacingApiError(err)} Reload to see the latest version before saving.`
        );
      } else {
        setError(userFacingApiError(err));
      }
    } finally {
      setIsCheckpointing(false);
    }
  };

  const handleDiscardDraft = () => {
    if (!itinerary) return;
    setDraftItinerary(itinerary);
    setPendingOps([]);
    setPendingSaveKey('');
    setIsEditingWorkingCopy(false);
    setSaveNotice('Discarded unsaved edits.');
    setError(null);
  };

  const handleRestoreVersion = async (sourceItineraryId: string) => {
    if (!tripId || !hasAuthIdentity) return;
    setError(null);
    setSaveNotice(null);
    try {
      const restored = await restoreItineraryVersion(
        tripId,
        sourceItineraryId,
        guestSessionId,
        itinerary?.versionNumber ?? null,
        crypto.randomUUID()
      );
      const mapped = mapItineraryResponse(restored);
      setItinerary(mapped);
      setDraftItinerary(mapped);
      setPendingOps([]);
      setIsEditingWorkingCopy(false);
      notifyVersionRestored(mapped);
      triggerReload();
    } catch (err) {
      notifyVersionRestoreFailed(err);
      throw err;
    }
  };

  const handleToggleFinalized = async () => {
    if (!tripId || !hasAuthIdentity || !itinerary) return;
    if (hasUnsavedChanges) {
      setError(
        'Save or discard your pending edits before changing finalization state.'
      );
      return;
    }
    setIsTogglingLifecycle(true);
    setError(null);
    setSaveNotice(null);
    try {
      const updated =
        itinerary.status === 'finalized'
          ? await reopenItinerary(
              tripId,
              itinerary.id,
              guestSessionId,
              itinerary.versionNumber
            )
          : await finalizeItinerary(
              tripId,
              itinerary.id,
              guestSessionId,
              itinerary.versionNumber
            );
      const mapped = mapItineraryResponse(updated);
      setItinerary(mapped);
      setDraftItinerary(mapped);
      notifyVersionFinalizationChanged(mapped);
      triggerReload();
    } catch (err) {
      notifyVersionFinalizationFailed(err);
      setError(userFacingApiError(err));
    } finally {
      setIsTogglingLifecycle(false);
    }
  };

  const handleExportPdfVersion = async () => {
    if (!tripId || !hasAuthIdentity || !itinerary || isExportingPdf) return;
    setIsExportingPdf(true);
    setError(null);
    try {
      const { blob, filename } = await downloadTripPdf(tripId, {
        itineraryId: itinerary.id,
        guestSessionId,
      });
      triggerBrowserFileDownload(blob, filename);
      setSaveNotice(`Downloaded PDF for version v${itinerary.versionNumber}.`);
      notify.success({
        title: 'PDF downloaded',
        description: filename,
      });
    } catch (err) {
      const msg = userFacingApiError(err);
      setError(msg);
      notify.error({
        title: 'PDF export failed',
        description: msg,
      });
    } finally {
      setIsExportingPdf(false);
    }
  };

  const handleSaveActivityDialog = async (payload: ActivityFormPayload) => {
    if (!workingItinerary) return;
    if (activityDialogMode === 'create') {
      const tempId = `draft-${crypto.randomUUID()}`;
      queueOperation(
        {
          operation_type: 'ADD_ACTIVITY',
          day_number: payload.target_day_number,
          title: payload.title,
          activity_type: payload.activity_type,
          start_time: payload.start_time,
          end_time: payload.end_time,
          location_name: payload.location_name,
          location_address: payload.location_address,
          latitude: payload.latitude,
          longitude: payload.longitude,
          cost_amount: payload.cost_amount,
          currency: payload.currency,
          description: payload.description,
          is_custom: true,
          is_must_visit: payload.is_must_visit,
        },
        (draft) => {
          const day = draft.days.find(
            (d) => d.dayNumber === payload.target_day_number
          );
          if (!day) return;
          day.activities.push({
            id: tempId,
            dayId: day.id,
            orderIndex: day.activities.length,
            title: payload.title,
            description: payload.description,
            activityType: payload.activity_type,
            startTime: payload.start_time,
            endTime: payload.end_time,
            durationMinutes: null,
            locationName: payload.location_name,
            locationAddress: payload.location_address,
            latitude: payload.latitude,
            longitude: payload.longitude,
            costAmount: payload.cost_amount,
            currency: payload.currency,
            sourceEvidenceIds: [],
            isCustom: true,
            isManuallyEdited: false,
            manuallyEditedFields: [],
            isMustVisit: payload.is_must_visit,
            metadata: {},
            createdAt: new Date().toISOString(),
            updatedAt: new Date().toISOString(),
          });
          day.activityCount = day.activities.length;
        },
        tempId
      );
      setSelectedDayNumber(payload.target_day_number);
    } else if (activityDialogMode === 'edit' && editingActivity) {
      const targetId = editingActivity.id;
      const isPersisted = !targetId.startsWith('draft-');
      if (!isPersisted) {
        const base = draftItinerary ?? itinerary;
        if (base) {
          const next = cloneItinerary(base);
          const src = next.days.find((d) =>
            d.activities.some((a) => a.id === targetId)
          );
          const dst = next.days.find(
            (d) => d.dayNumber === payload.target_day_number
          );
          if (src && dst) {
            const idx = src.activities.findIndex((a) => a.id === targetId);
            if (idx >= 0) {
              const [item] = src.activities.splice(idx, 1);
              item.dayId = dst.id;
              item.title = payload.title;
              item.activityType = payload.activity_type;
              item.startTime = payload.start_time;
              item.endTime = payload.end_time;
              item.locationName = payload.location_name;
              item.locationAddress = payload.location_address;
              item.latitude = payload.latitude;
              item.longitude = payload.longitude;
              item.costAmount = payload.cost_amount;
              item.currency = payload.currency;
              item.description = payload.description;
              item.isMustVisit = payload.is_must_visit;
              dst.activities.push(item);
              src.activityCount = src.activities.length;
              dst.activityCount = dst.activities.length;
            }
          }
          next.activitiesCount = next.days.reduce(
            (sum, d) => sum + d.activities.length,
            0
          );
          setDraftItinerary(next);
          setPendingOps((prev) =>
            prev.map((entry) =>
              entry.tempId === targetId
                ? {
                    ...entry,
                    op: {
                      ...entry.op,
                      day_number: payload.target_day_number,
                      title: payload.title,
                      activity_type: payload.activity_type,
                      start_time: payload.start_time,
                      end_time: payload.end_time,
                      location_name: payload.location_name,
                      location_address: payload.location_address,
                      latitude: payload.latitude,
                      longitude: payload.longitude,
                      cost_amount: payload.cost_amount,
                      currency: payload.currency,
                      description: payload.description,
                      is_must_visit: payload.is_must_visit,
                    },
                  }
                : entry
            )
          );
          setPendingSaveKey(crypto.randomUUID());
          setSaveNotice(null);
          setSelectedDayNumber(payload.target_day_number);
        }
      } else {
        if (payload.target_day_number !== selectedDayNumber) {
          queueOperation(
            {
              operation_type: 'MOVE_ACTIVITY',
              activity_id: targetId,
              target_day_number: payload.target_day_number,
              start_time: payload.start_time,
              end_time: payload.end_time,
            },
            (draft) => {
              const src = draft.days.find((d) =>
                d.activities.some((a) => a.id === targetId)
              );
              const dst = draft.days.find(
                (d) => d.dayNumber === payload.target_day_number
              );
              if (!src || !dst) return;
              const idx = src.activities.findIndex((a) => a.id === targetId);
              if (idx < 0) return;
              const [moved] = src.activities.splice(idx, 1);
              moved.title = payload.title;
              moved.activityType = payload.activity_type;
              moved.startTime = payload.start_time;
              moved.endTime = payload.end_time;
              moved.locationName = payload.location_name;
              moved.locationAddress = payload.location_address;
              moved.latitude = payload.latitude;
              moved.longitude = payload.longitude;
              moved.costAmount = payload.cost_amount;
              moved.currency = payload.currency;
              moved.description = payload.description;
              moved.isMustVisit = payload.is_must_visit;
              moved.isManuallyEdited = true;
              dst.activities.push(moved);
              src.activityCount = src.activities.length;
              dst.activityCount = dst.activities.length;
            }
          );
          setSelectedDayNumber(payload.target_day_number);
        }
        queueOperation(
          {
            operation_type: 'UPDATE_ACTIVITY',
            activity_id: targetId,
            title: payload.title,
            activity_type: payload.activity_type,
            start_time: payload.start_time,
            end_time: payload.end_time,
            location_name: payload.location_name,
            location_address: payload.location_address,
            latitude: payload.latitude,
            longitude: payload.longitude,
            cost_amount: payload.cost_amount,
            currency: payload.currency,
            description: payload.description,
            is_must_visit: payload.is_must_visit,
          },
          (draft) => {
            for (const day of draft.days) {
              const found = day.activities.find((a) => a.id === targetId);
              if (found) {
                found.title = payload.title;
                found.activityType = payload.activity_type;
                found.startTime = payload.start_time;
                found.endTime = payload.end_time;
                found.locationName = payload.location_name;
                found.locationAddress = payload.location_address;
                found.latitude = payload.latitude;
                found.longitude = payload.longitude;
                found.costAmount = payload.cost_amount;
                found.currency = payload.currency;
                found.description = payload.description;
                found.isMustVisit = payload.is_must_visit;
                found.isManuallyEdited = true;
              }
            }
          }
        );
      }
    }
    setActivityDialogMode(null);
    setEditingActivity(null);
  };

  const handleSaveDayDialog = async (payload: {
    title: string;
    date: string | null;
    description: string | null;
    notes: string | null;
  }) => {
    queueOperation(
      {
        operation_type: 'UPDATE_DAY',
        day_number: selectedDayNumber,
        day_title: payload.title,
        day_date: payload.date,
        day_description: payload.description,
        day_notes: payload.notes,
      },
      (draft) => {
        const day = draft.days.find((d) => d.dayNumber === selectedDayNumber);
        if (!day) return;
        day.title = payload.title;
        day.date = payload.date;
        day.description = payload.description;
        day.notes = payload.notes;
      }
    );
    setEditingDayOpen(false);
  };

  const handleDeleteActivity = (activityId: string) => {
    if (activityId.startsWith('draft-')) {
      // Remove draft-only item from both working snapshot and queued ADD_ACTIVITY ops
      const base = draftItinerary ?? itinerary;
      if (!base) return;
      const next = cloneItinerary(base);
      for (const day of next.days) {
        day.activities = day.activities.filter((a) => a.id !== activityId);
        day.activityCount = day.activities.length;
      }
      next.activitiesCount = next.days.reduce(
        (sum, d) => sum + d.activities.length,
        0
      );
      setDraftItinerary(next);
      setPendingOps((prev) =>
        prev.filter((entry) => entry.tempId !== activityId)
      );
      setPendingSaveKey(crypto.randomUUID());
      setSaveNotice(null);
      return;
    }
    queueOperation(
      {
        operation_type: 'REMOVE_ACTIVITY',
        activity_id: activityId,
      },
      (draft) => {
        for (const day of draft.days) {
          day.activities = day.activities.filter((a) => a.id !== activityId);
          day.activityCount = day.activities.length;
        }
      }
    );
  };

  const handleMoveOrder = (
    dayNumber: number,
    activities: ItineraryActivity[],
    index: number,
    direction: -1 | 1
  ) => {
    const swapIdx = index + direction;
    if (swapIdx < 0 || swapIdx >= activities.length) return;
    const reordered = [...activities];
    const [moved] = reordered.splice(index, 1);
    reordered.splice(swapIdx, 0, moved);
    const orderedPersistedIds = reordered
      .filter((a) => !a.id.startsWith('draft-'))
      .map((a) => a.id);

    if (orderedPersistedIds.length !== reordered.length) {
      setError(
        'Save pending new activities before reordering mixed draft items.'
      );
      return;
    }

    queueOperation(
      {
        operation_type: 'REORDER_ACTIVITIES',
        day_number: dayNumber,
        ordered_activity_ids: orderedPersistedIds,
      },
      (draft) => {
        const day = draft.days.find((d) => d.dayNumber === dayNumber);
        if (!day) return;
        day.activities = reordered.map((a, idx) => ({ ...a, orderIndex: idx }));
      }
    );
  };

  if (loading || isLoading) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="bg-background border-border flex shrink-0 flex-col gap-1 border-b px-4 py-3">
          <h2 className="text-lg font-bold">Itinerary</h2>
          <p className="text-muted-foreground text-sm">
            A practical day-by-day plan built from your confirmed details
          </p>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <Card className="bg-muted/40 mx-auto mt-8 w-full max-w-lg border-dashed shadow-none">
            <CardContent className="text-muted-foreground flex items-center gap-3 py-8">
              <Spinner />
              <span className="text-sm">Loading your itinerary…</span>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  const selectedDay =
    workingItinerary?.days.find((d) => d.dayNumber === selectedDayNumber) ??
    workingItinerary?.days[0] ??
    null;

  const isFinalized = Boolean(itinerary?.isCurrentlyFinalized);
  const canEditWorkingCopy = !isFinalized || isEditingWorkingCopy;
  const isAwaitingReview =
    job?.status === 'awaiting_attraction_review' &&
    (job.shortlist?.length ?? 0) > 0;
  const isJobRunning = job !== null && ACTIVE_JOB_STATUSES.has(job.status);

  const dayDetailsMap = (workingItinerary?.generationMetadata?.day_details ??
    {}) as Record<
    string,
    {
      geographic_zone?: string;
      theme?: string;
      feasibility_score?: number;
      image_url?: string | null;
      image_search_url?: string | null;
      image_source_name?: string | null;
      image_source_url?: string | null;
      image_attribution?: string | null;
      image_license?: string | null;
      image_license_url?: string | null;
      image_alt_text?: string | null;
      accommodation_anchor?: {
        id?: string | null;
        name?: string | null;
        neighborhood?: string | null;
        selection_source?: string | null;
      } | null;
    }
  >;
  const selectedDayMeta = selectedDay
    ? dayDetailsMap[String(selectedDay.dayNumber)]
    : undefined;
  const budgetMeta = workingItinerary?.generationMetadata?.budget_analysis as
    | {
        is_within_budget?: boolean | null;
        completeness_status?: string;
        explanation?: string;
        suggestions?: string[];
      }
    | undefined;
  const feasibilityScore = workingItinerary?.generationMetadata
    ?.feasibility_score as number | undefined;
  const statusMeta = itinerary ? itineraryStatusLabel(itinerary) : null;

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="bg-background border-border flex shrink-0 flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-lg font-bold">Itinerary</h2>
          <p className="text-muted-foreground text-sm">
            Save versions, compare changes, and finalize your trip plan
          </p>
        </div>
        {itinerary && (
          <div className="flex max-w-full flex-wrap items-center gap-1.5">
            {versions.length > 0 && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setHistoryOpen(true)}
                className="shrink-0 gap-1.5"
              >
                <History className="size-3.5" />
                History ({versions.length})
              </Button>
            )}
            <Button
              type="button"
              variant={hasUnsavedChanges ? 'default' : 'outline'}
              size="sm"
              disabled={isCheckpointing}
              onClick={() => void handleSaveCheckpoint()}
              className="shrink-0 gap-1.5"
            >
              <BookmarkPlus className="size-3.5" />
              {isCheckpointing
                ? 'Saving...'
                : hasUnsavedChanges
                  ? `Save Checkpoint (${pendingOps.length})`
                  : 'Save Checkpoint'}
            </Button>
            <Button
              type="button"
              variant={isFinalized ? 'outline' : 'default'}
              size="sm"
              disabled={isTogglingLifecycle}
              onClick={handleToggleFinalized}
              className="shrink-0 gap-1.5"
            >
              {isFinalized ? (
                <>
                  <Unlock className="size-3.5" />
                  {isTogglingLifecycle ? 'Reopening...' : 'Reopen Draft'}
                </>
              ) : (
                <>
                  <Lock className="size-3.5" />
                  {isTogglingLifecycle ? 'Finalizing...' : 'Finalize'}
                </>
              )}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isExportingPdf}
              onClick={() => void handleExportPdfVersion()}
              className="shrink-0 gap-1.5"
            >
              <FileDown className="size-3.5" />
              {isExportingPdf
                ? 'Exporting PDF...'
                : `PDF v${itinerary.versionNumber}`}
            </Button>
            {hasResult &&
              !isJobRunning &&
              !isAwaitingReview &&
              !isFinalized && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={isStartingJob || isJobRunning}
                  onClick={handleRegenerateClick}
                  className="shrink-0 gap-1.5"
                >
                  <RefreshCw className="size-3.5" />
                  {isStartingJob ? 'Starting...' : 'Regenerate'}
                </Button>
              )}
          </div>
        )}
      </div>

      <div className="min-h-0 min-w-0 flex-1 overflow-y-auto p-4">
        {error && (
          <Alert
            variant="destructive"
            className="mx-auto mb-4 w-full max-w-3xl"
          >
            <AlertTitle>Itinerary could not be updated</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-4">
              <span>{error}</span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleRetry}
              >
                <RotateCcw className="size-3.5" />
                Refresh
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {saveNotice && (
          <Alert className="mx-auto mb-4 w-full max-w-3xl">
            <CheckCircle2 className="size-4" />
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>{saveNotice}</span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setSaveNotice(null)}
                className="h-6 px-2 text-xs"
              >
                Dismiss
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {isJobRunning && !itinerary && (
          <Card className="border-primary/30 bg-primary/5 mx-auto my-6 w-full max-w-xl shadow-sm">
            <CardContent className="flex flex-col items-center gap-3 py-8 text-center">
              <div className="bg-primary/20 text-primary flex size-12 animate-pulse items-center justify-center rounded-full">
                <Sparkles className="size-5" />
              </div>
              <div>
                <h3 className="text-base font-semibold">
                  Crafting Your Personalized Itinerary
                </h3>
                <p className="text-muted-foreground mt-1 text-sm">
                  {job.status === 'queued' &&
                    'Initializing itinerary planning engine...'}
                  {job.status === 'selecting_attractions' &&
                    'Grouping attractions by area and preparing your shortlist...'}
                  {job.status === 'scheduling' &&
                    'Building feasible day schedules, travel legs, and meal breaks...'}
                  {job.status === 'validating' &&
                    'Verifying schedule feasibility and reconciling budget totals...'}
                </p>
              </div>
              <div className="text-muted-foreground mt-2 flex items-center gap-2 text-xs">
                <Spinner />
                <span>Background processing in progress...</span>
              </div>
            </CardContent>
          </Card>
        )}

        {isJobRunning && itinerary && (
          <Alert className="border-primary/30 bg-primary/5 mx-auto mb-4 w-full max-w-3xl">
            <Spinner />
            <AlertTitle>Regenerating itinerary in background</AlertTitle>
            <AlertDescription>
              {job.status === 'queued' &&
                'Initializing itinerary planning engine... Your current itinerary stays visible until the new version is ready.'}
              {job.status === 'selecting_attractions' &&
                'Grouping attractions by area and preparing your shortlist... Your current itinerary stays visible until the new version is ready.'}
              {job.status === 'scheduling' &&
                'Building feasible day schedules, travel legs, and meal breaks... Your current itinerary stays visible until the new version is ready.'}
              {job.status === 'validating' &&
                'Verifying schedule feasibility and reconciling budget totals... Your current itinerary stays visible until the new version is ready.'}
            </AlertDescription>
          </Alert>
        )}

        {isAwaitingReview && (
          <div className="mx-auto w-full max-w-4xl min-w-0 pb-6">
            <AttractionReviewCard
              shortlist={job!.shortlist}
              destination={destination}
              isSubmitting={isSubmittingReview}
              onSubmit={handleReviewSubmit}
            />
          </div>
        )}

        {!itinerary && !isJobRunning && !isAwaitingReview && (
          <Card className="mx-auto mt-8 w-full max-w-lg border-dashed shadow-none">
            <CardContent className="flex flex-col items-center gap-3 py-10 text-center">
              <div className="bg-accent-soft text-accent flex size-10 items-center justify-center rounded-full">
                <CalendarDays size={18} />
              </div>
              <div>
                <p className="font-medium">
                  Itinerary hasn&apos;t been generated yet
                </p>
                <p className="text-muted-foreground mt-1 text-sm">
                  {hasResult
                    ? 'Your research is ready! Generate a practical itinerary organized by zone and realistic travel times.'
                    : 'Confirm your trip details and complete destination research before building an itinerary.'}
                </p>
              </div>
              <div className="mt-2 flex w-full flex-col items-center gap-3">
                {hasResult && needsSpecificityDecision ? (
                  <div className="w-full space-y-3 rounded-lg border p-4 text-left">
                    <div className="space-y-1">
                      <p className="text-sm font-semibold">
                        Confirm destinations before building itinerary
                      </p>
                      <p className="text-muted-foreground text-xs">
                        {resolvedSpecificityMessage}
                      </p>
                    </div>
                    {suggestedDestinationsList.length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {suggestedDestinationsList.map((loc) => {
                          const checked = selectedCities.includes(loc.name);
                          return (
                            <label
                              key={loc.normalizedName || loc.name}
                              className="bg-muted/40 flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs"
                            >
                              <Checkbox
                                checked={checked}
                                onCheckedChange={(val) =>
                                  toggleSuggestedCity(loc.name, val === true)
                                }
                              />
                              <span>{loc.name}</span>
                            </label>
                          );
                        })}
                      </div>
                    )}
                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="custom-confirmed-cities"
                        className="text-xs font-medium"
                      >
                        Or enter specific cities / areas (comma-separated)
                      </label>
                      <Input
                        id="custom-confirmed-cities"
                        placeholder="e.g. Tokyo, Kyoto"
                        value={customCitiesInput}
                        onChange={(e) => setCustomCitiesInput(e.target.value)}
                      />
                    </div>
                    <div className="flex flex-wrap items-center justify-end gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={isStartingJob}
                        onClick={() =>
                          void handleStartGeneration({
                            allowBroadItinerary: true,
                            destinationScopeMode: 'country_wide',
                          })
                        }
                      >
                        Generate Country-Wide Itinerary
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        disabled={isStartingJob}
                        onClick={handleConfirmCitiesAndGenerate}
                        className="gap-1.5"
                      >
                        <Sparkles className="size-3.5" />
                        {isStartingJob
                          ? 'Starting Planner...'
                          : 'Confirm Cities & Generate'}
                      </Button>
                    </div>
                  </div>
                ) : hasResult ? (
                  <Button
                    type="button"
                    disabled={isStartingJob}
                    onClick={() => void handleStartGeneration()}
                    className="gap-2"
                  >
                    <Sparkles className="size-3.5" />
                    {isStartingJob
                      ? 'Starting Planner...'
                      : 'Generate Itinerary with AI'}
                  </Button>
                ) : (
                  <Button type="button" variant="outline" onClick={onGoToChat}>
                    <Compass className="size-4" />
                    Back to the assistant
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>
        )}

        {itinerary && workingItinerary && (
          <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-col gap-5 pb-12">
            {hasUnsavedChanges && (
              <Alert className="border-primary/40 bg-primary/5">
                <BookmarkPlus className="size-4" />
                <AlertTitle>Unsaved working-copy changes</AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    {pendingOps.length} staged edit
                    {pendingOps.length === 1 ? '' : 's'} on v
                    {itinerary.versionNumber}. Save Checkpoint to create the
                    next immutable Draft.
                  </span>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={isCheckpointing}
                      onClick={handleDiscardDraft}
                    >
                      Discard
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      disabled={isCheckpointing}
                      onClick={() => void handleSaveCheckpoint()}
                    >
                      {isCheckpointing ? 'Saving...' : 'Save Checkpoint'}
                    </Button>
                  </div>
                </AlertDescription>
              </Alert>
            )}

            {isFinalized && !isEditingWorkingCopy && (
              <Alert>
                <Lock className="size-4" />
                <AlertTitle>
                  Official Finalized Plan (v{itinerary.versionNumber})
                </AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Finalized snapshots are immutable and ready to share/export.
                    Edit a working copy to create a new Draft while keeping v
                    {itinerary.versionNumber} preserved in history.
                  </span>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => setIsEditingWorkingCopy(true)}
                    >
                      Edit Working Copy
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={isTogglingLifecycle}
                      onClick={handleToggleFinalized}
                    >
                      Reopen Draft
                    </Button>
                  </div>
                </AlertDescription>
              </Alert>
            )}

            {isFinalized && isEditingWorkingCopy && !hasUnsavedChanges && (
              <Alert>
                <Edit2 className="size-4" />
                <AlertTitle>
                  Editing working copy of finalized v{itinerary.versionNumber}
                </AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Changes stay in your working copy until you click Save
                    Checkpoint, which creates a new Draft while keeping v
                    {itinerary.versionNumber} untouched.
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setIsEditingWorkingCopy(false)}
                  >
                    Exit Working Copy
                  </Button>
                </AlertDescription>
              </Alert>
            )}

            {publicationStatus?.has_unpublished_draft_changes &&
              publicationStatus.official_version_number != null && (
                <Alert>
                  <Clock className="size-4" />
                  <AlertDescription>
                    Newer unpublished draft changes exist on v
                    {itinerary.versionNumber}. Official finalized snapshot
                    remains v{publicationStatus.official_version_number} until
                    you finalize the updated version.
                  </AlertDescription>
                </Alert>
              )}

            {displayedProposal && (
              <ItineraryProposalCard
                proposal={displayedProposal}
                activeVersionNumber={itinerary.versionNumber}
                isApplying={
                  isApplyingProposal || localBusyProposalAction === 'approve'
                }
                isRejecting={
                  isRejectingProposal || localBusyProposalAction === 'reject'
                }
                isRevising={
                  isRevisingProposal || localBusyProposalAction === 'revise'
                }
                onApprove={handleProposalApprove}
                onReject={handleProposalReject}
                onRevise={handleProposalRevise}
              />
            )}

            <Card className="w-full">
              <CardContent className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center">
                <Input
                  aria-label="Ask AI to edit itinerary"
                  placeholder="Ask AI to adjust your itinerary (e.g. Swap Day 2 afternoon or add a food tour)"
                  value={aiEditPrompt}
                  onChange={(e) => setAiEditPrompt(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && aiEditPrompt.trim()) {
                      e.preventDefault();
                      void handleCreateProposal();
                    }
                  }}
                  disabled={isCreatingProposal}
                  className="flex-1"
                />
                <Button
                  type="button"
                  size="sm"
                  disabled={isCreatingProposal || !aiEditPrompt.trim()}
                  onClick={() => void handleCreateProposal()}
                  className="shrink-0 gap-1.5"
                >
                  <Sparkles className="size-3.5" />
                  {isCreatingProposal
                    ? 'Drafting preview...'
                    : 'Preview AI Edit'}
                </Button>
              </CardContent>
            </Card>

            <Card className="w-full overflow-hidden">
              <CardHeader className="pb-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="flex min-w-0 items-center gap-2 text-xl wrap-break-word">
                    <Sparkles className="text-accent size-5 shrink-0" />
                    <span className="min-w-0 wrap-break-word">
                      {workingItinerary.title}
                    </span>
                  </CardTitle>
                  <div className="flex max-w-full flex-wrap items-center gap-1.5">
                    {typeof feasibilityScore === 'number' && (
                      <Badge variant="outline">
                        Feasibility {feasibilityScore}/100
                      </Badge>
                    )}
                    <Badge variant="default">Current</Badge>
                    <Badge variant="secondary">
                      v{itinerary.versionNumber}
                    </Badge>
                    {statusMeta && (
                      <Badge
                        variant={statusMeta.variant}
                        className={statusMeta.className}
                      >
                        {statusMeta.label}
                      </Badge>
                    )}
                  </div>
                </div>
                {itinerary.versionSummary && (
                  <p className="text-muted-foreground text-xs">
                    {itinerary.versionSummary}
                  </p>
                )}
                {workingItinerary.description && (
                  <p className="text-muted-foreground mt-1 text-sm">
                    {workingItinerary.description}
                  </p>
                )}
              </CardHeader>
              <CardContent className="flex flex-col gap-3 text-xs">
                <div className="flex flex-wrap items-center gap-4">
                  <span className="text-muted-foreground flex items-center gap-1">
                    <CalendarDays className="size-3.5" />
                    {workingItinerary.daysCount}{' '}
                    {workingItinerary.daysCount === 1 ? 'day' : 'days'}
                  </span>
                  <span className="text-muted-foreground flex items-center gap-1">
                    <Tag className="size-3.5" />
                    {workingItinerary.activitiesCount}{' '}
                    {workingItinerary.activitiesCount === 1
                      ? 'activity'
                      : 'activities'}
                  </span>
                  {workingItinerary.totalCost !== null && (
                    <span className="text-foreground flex items-center gap-1 font-medium">
                      <Wallet className="size-3.5" />
                      Est.{' '}
                      {formatResearchMoney(
                        workingItinerary.totalCost,
                        workingItinerary.currency
                      )}
                    </span>
                  )}
                </div>

                {budgetMeta && (
                  <div className="bg-muted/40 rounded-md p-3 text-xs">
                    <div className="text-foreground flex flex-wrap items-center gap-1.5 font-medium">
                      {budgetMeta.is_within_budget === true ? (
                        <>
                          <CheckCircle2 className="text-accent size-3.5" />
                          <span>Within Budget</span>
                        </>
                      ) : (
                        <>
                          <AlertCircle className="text-muted-foreground size-3.5" />
                          <span>
                            {budgetMeta.is_within_budget === false
                              ? 'Exceeds Target Budget'
                              : 'Partial / Estimated Budget'}
                          </span>
                        </>
                      )}
                      {budgetMeta.completeness_status && (
                        <Badge
                          variant="outline"
                          className="text-[10px] capitalize"
                        >
                          {budgetMeta.completeness_status}
                        </Badge>
                      )}
                    </div>
                    {budgetMeta.explanation && (
                      <p className="text-muted-foreground mt-1">
                        {budgetMeta.explanation}
                      </p>
                    )}
                    {budgetMeta.suggestions &&
                      budgetMeta.suggestions.length > 0 && (
                        <ul className="text-muted-foreground mt-1.5 list-disc space-y-0.5 pl-4">
                          {budgetMeta.suggestions.map((tip) => (
                            <li key={tip}>{tip}</li>
                          ))}
                        </ul>
                      )}
                  </div>
                )}
              </CardContent>
            </Card>

            {workingItinerary.days.length > 1 && (
              <div className="flex flex-wrap gap-2">
                {workingItinerary.days.map((day) => {
                  const isSelected = day.dayNumber === selectedDayNumber;
                  return (
                    <Button
                      key={day.id}
                      type="button"
                      variant={isSelected ? 'default' : 'outline'}
                      size="sm"
                      onClick={() => setSelectedDayNumber(day.dayNumber)}
                      className="rounded-full"
                    >
                      Day {day.dayNumber}
                    </Button>
                  );
                })}
              </div>
            )}

            {selectedDay ? (
              <Card className="w-full overflow-hidden">
                <CardHeader className="border-border border-b pb-4">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <CardTitle className="min-w-0 text-lg wrap-break-word">
                          Day {selectedDay.dayNumber}: {selectedDay.title}
                        </CardTitle>
                        {selectedDayMeta?.geographic_zone && (
                          <Badge
                            variant="secondary"
                            className="max-w-full whitespace-normal capitalize"
                          >
                            {selectedDayMeta.geographic_zone}
                          </Badge>
                        )}
                        {selectedDayMeta?.accommodation_anchor?.name && (
                          <Badge
                            variant="outline"
                            className="max-w-full whitespace-normal"
                          >
                            Stay: {selectedDayMeta.accommodation_anchor.name}
                          </Badge>
                        )}
                      </div>
                      {selectedDay.date && (
                        <p className="text-muted-foreground mt-0.5 text-xs">
                          {selectedDay.date}
                        </p>
                      )}
                      {selectedDay.description && (
                        <p className="text-muted-foreground mt-2 text-sm leading-relaxed">
                          {selectedDay.description}
                        </p>
                      )}
                      {selectedDay.notes && (
                        <p className="text-muted-foreground mt-1 text-xs italic">
                          Note: {selectedDay.notes}
                        </p>
                      )}
                    </div>
                    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 sm:flex-col sm:items-end sm:gap-1.5">
                      <div className="flex flex-wrap items-center gap-1.5 sm:justify-end">
                        <Badge variant="outline">
                          {selectedDay.activities.length} planned
                        </Badge>
                        {canEditWorkingCopy && (
                          <>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => setEditingDayOpen(true)}
                              className="h-7 gap-1 px-2 text-xs"
                            >
                              <Edit2 className="size-3" />
                              Edit Day
                            </Button>
                            <Button
                              type="button"
                              variant="default"
                              size="sm"
                              onClick={() => {
                                setEditingActivity(null);
                                setActivityDialogMode('create');
                              }}
                              className="h-7 gap-1 px-2 text-xs"
                            >
                              <Plus className="size-3" />
                              Add Activity
                            </Button>
                          </>
                        )}
                      </div>
                      <EntityImage
                        imageUrl={selectedDayMeta?.image_url}
                        sourceName={selectedDayMeta?.image_source_name}
                        sourceUrl={selectedDayMeta?.image_source_url}
                        attribution={selectedDayMeta?.image_attribution}
                        license={selectedDayMeta?.image_license}
                        licenseUrl={selectedDayMeta?.image_license_url}
                        altText={selectedDayMeta?.image_alt_text}
                        alt={selectedDay.title}
                        compact
                        className="h-14 w-24"
                      />
                    </div>
                  </div>
                  {selectedDayMeta?.image_search_url && (
                    <ExternalLinksBar
                      imageSearchUrl={selectedDayMeta.image_search_url}
                      className="mt-2"
                    />
                  )}
                </CardHeader>
                <CardContent className="pt-5">
                  {selectedDay.activities.length === 0 ? (
                    <p className="text-muted-foreground py-6 text-center text-sm">
                      No activities planned for this day yet.
                    </p>
                  ) : (
                    <ItemGroup className="gap-3">
                      {selectedDay.activities.map((activity, idx) => (
                        <ActivityItem
                          key={activity.id}
                          activity={activity}
                          index={idx + 1}
                          totalCount={selectedDay.activities.length}
                          destination={destination}
                          sourceContext={itinerarySourceContext}
                          disabled={!canEditWorkingCopy}
                          onEdit={() => {
                            setEditingActivity(activity);
                            setActivityDialogMode('edit');
                          }}
                          onDelete={() => handleDeleteActivity(activity.id)}
                          onMoveUp={() =>
                            handleMoveOrder(
                              selectedDay.dayNumber,
                              selectedDay.activities,
                              idx,
                              -1
                            )
                          }
                          onMoveDown={() =>
                            handleMoveOrder(
                              selectedDay.dayNumber,
                              selectedDay.activities,
                              idx,
                              1
                            )
                          }
                        />
                      ))}
                    </ItemGroup>
                  )}
                </CardContent>
              </Card>
            ) : null}
          </div>
        )}
      </div>

      {workingItinerary && (
        <>
          <ActivityEditorDialog
            open={activityDialogMode !== null}
            onOpenChange={(open) => {
              if (!open) {
                setActivityDialogMode(null);
                setEditingActivity(null);
              }
            }}
            mode={activityDialogMode ?? 'create'}
            activity={editingActivity}
            currentDayNumber={selectedDay?.dayNumber ?? 1}
            days={workingItinerary.days}
            defaultCurrency={workingItinerary.currency}
            isSaving={false}
            onSave={handleSaveActivityDialog}
          />

          <DayEditorDialog
            open={editingDayOpen}
            onOpenChange={setEditingDayOpen}
            day={selectedDay}
            isSaving={false}
            onSave={handleSaveDayDialog}
          />

          {tripId && hasAuthIdentity && (
            <ItineraryVersionDialog
              open={historyOpen}
              onOpenChange={setHistoryOpen}
              tripId={tripId}
              guestSessionId={guestSessionId}
              versions={versions}
              activeVersionId={itinerary?.id ?? null}
              activeVersionNumber={itinerary?.versionNumber ?? 1}
              onRestoreVersion={handleRestoreVersion}
            />
          )}

          <Dialog
            open={regenerateConfirmOpen}
            onOpenChange={setRegenerateConfirmOpen}
          >
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Discard unsaved edits and regenerate?</DialogTitle>
                <DialogDescription>
                  You have {pendingOps.length} unsaved itinerary edit
                  {pendingOps.length === 1 ? '' : 's'}. Regenerating will build
                  a new version and replace these unsaved changes once the new
                  version completes. Your current itinerary stays visible until
                  then.
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setRegenerateConfirmOpen(false)}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  onClick={() => {
                    setRegenerateConfirmOpen(false);
                    void handleStartGeneration();
                  }}
                >
                  Regenerate anyway
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </>
      )}
    </div>
  );
}

function ActivityItem({
  activity,
  index,
  totalCount,
  destination,
  sourceContext,
  disabled,
  onEdit,
  onDelete,
  onMoveUp,
  onMoveDown,
}: {
  activity: ItineraryActivity;
  index: number;
  totalCount: number;
  destination: string;
  sourceContext?: SourceContext;
  disabled: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onMoveUp: () => void;
  onMoveDown: () => void;
}) {
  const ctx = useMemo(
    () => sourceContext ?? buildSourceContext([]),
    [sourceContext]
  );
  const timeFormatted = formatActivityTime(
    activity.startTime,
    activity.endTime
  );
  const durationFormatted = formatActivityDuration(activity.durationMinutes);

  const imageUrl = (activity.metadata?.image_url as string) || null;
  const imageSearchUrl =
    (activity.metadata?.image_search_url as string) ||
    (activity.activityType === 'attraction' ||
    activity.activityType === 'activity'
      ? googleImagesSearchUrl(activity.title, destination)
      : null);
  const bookingLinks =
    (activity.metadata?.booking_links as Array<{
      label: string;
      url: string;
      provider: string;
    }>) || [];
  const transitMins =
    (activity.metadata?.travel_from_prev_duration_minutes as number) || null;
  const transitDist =
    typeof activity.metadata?.travel_from_prev_distance_km === 'number'
      ? (activity.metadata.travel_from_prev_distance_km as number)
      : null;
  const transitBasis =
    (activity.metadata?.travel_distance_basis as string) || null;
  const travelMode = (activity.metadata?.travel_mode as string) || null;
  const travelDisclaimer =
    (activity.metadata?.travel_disclaimer as string) || null;
  const openingHours = (activity.metadata?.opening_hours as string) || null;
  const hoursVerified = activity.metadata?.opening_hours_verified as
    | boolean
    | undefined;
  const priceTier = (activity.metadata?.price_tier as string) || null;
  const affordabilityStatus =
    (activity.metadata?.affordability_status as string) || null;

  return (
    <div className="flex flex-col gap-1.5">
      {transitMins && transitMins > 0 && (
        <div
          title={travelDisclaimer ?? undefined}
          className="text-muted-foreground ml-7 flex flex-wrap items-center gap-1.5 text-[11px]"
        >
          <Car className="size-3" />
          <span>
            ~{transitMins} mins
            {transitDist !== null
              ? ` (${transitDist} km, ${transitBasis === 'straight_line' ? 'straight-line' : 'est. route'})`
              : ''}{' '}
            {travelMode ? `via ${travelMode.replace(/_/g, ' ')}` : 'transit'}{' '}
            (approx.)
          </span>
        </div>
      )}

      <Item
        variant="outline"
        size="sm"
        className="min-w-0 items-start gap-3 overflow-hidden py-3"
      >
        <div className="bg-muted text-muted-foreground flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold">
          {index}
        </div>

        <EntityImage
          imageUrl={imageUrl}
          sourceName={(activity.metadata?.image_source_name as string) || null}
          sourceUrl={(activity.metadata?.image_source_url as string) || null}
          attribution={(activity.metadata?.image_attribution as string) || null}
          license={(activity.metadata?.image_license as string) || null}
          licenseUrl={(activity.metadata?.image_license_url as string) || null}
          altText={(activity.metadata?.image_alt_text as string) || null}
          alt={activity.title}
          compact
          className="size-14 shrink-0"
        />

        <ItemContent className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <ItemTitle className="text-sm font-semibold">
              {activity.title}
            </ItemTitle>
            <div className="flex flex-wrap items-center gap-1">
              <Badge variant="secondary" className="text-[11px]">
                {activityTypeLabel(activity.activityType)}
              </Badge>
              {priceTier && priceTier !== 'unknown' && (
                <Badge variant="outline" className="text-[11px] capitalize">
                  {priceTier}
                </Badge>
              )}
              {affordabilityStatus === 'within_budget' && (
                <Badge variant="secondary" className="text-[11px]">
                  Within budget
                </Badge>
              )}
              {affordabilityStatus === 'above_budget' && (
                <Badge variant="destructive" className="text-[11px]">
                  Above budget
                </Badge>
              )}
              {activity.isMustVisit && (
                <Badge variant="default" className="text-[11px]">
                  Must Visit
                </Badge>
              )}
              {activity.isCustom && (
                <Badge variant="outline" className="text-[11px]">
                  Custom
                </Badge>
              )}
              {activity.isManuallyEdited && (
                <Badge
                  variant="outline"
                  title={
                    activity.manuallyEditedFields.length > 0
                      ? `Protected fields: ${activity.manuallyEditedFields.join(', ')}`
                      : undefined
                  }
                  className="text-[11px]"
                >
                  Edited
                </Badge>
              )}
              <EntityCitations
                evidenceRefs={activity.evidenceRefs}
                sourceIds={activity.sourceEvidenceIds}
                sourceMap={ctx.sourceMap}
                citationNumberById={ctx.citationNumberById}
                sourceByNumber={ctx.sourceByNumber}
                showUnsourcedBadge={
                  activity.isCustom &&
                  (activity.evidenceRefs?.length ?? 0) === 0 &&
                  activity.sourceEvidenceIds.length === 0
                }
                unsourcedLabel="User-added"
              />
              {!disabled && (
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    disabled={index <= 1}
                    aria-label={`Move ${activity.title} up`}
                    onClick={onMoveUp}
                    className="size-6"
                  >
                    <ArrowUp className="size-3" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    disabled={index >= totalCount}
                    aria-label={`Move ${activity.title} down`}
                    onClick={onMoveDown}
                    className="size-6"
                  >
                    <ArrowDown className="size-3" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Edit ${activity.title}`}
                    onClick={onEdit}
                    className="size-6"
                  >
                    <Edit2 className="size-3" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Remove ${activity.title}`}
                    onClick={onDelete}
                    className="size-6"
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </>
              )}
            </div>
          </div>

          {activity.description && (
            <ItemDescription className="text-muted-foreground mt-1 text-xs leading-normal">
              {activity.description}
            </ItemDescription>
          )}

          <div className="text-muted-foreground mt-2 flex flex-wrap items-center gap-3 text-xs">
            {timeFormatted && (
              <span className="flex items-center gap-1">
                <Clock className="size-3" />
                {timeFormatted}
              </span>
            )}
            {durationFormatted && <span>({durationFormatted})</span>}
            {activity.locationName && (
              <span className="flex items-center gap-1 capitalize">
                <MapPin className="size-3" />
                {activity.locationName}
              </span>
            )}
            {activity.costAmount !== null && (
              <span className="flex items-center gap-1">
                <Wallet className="size-3" />
                {activity.costAmount === 0
                  ? 'Free'
                  : formatResearchMoney(
                      activity.costAmount,
                      activity.currency ?? null
                    )}
              </span>
            )}
            {openingHours ? (
              <span>Hours: {openingHours}</span>
            ) : (
              hoursVerified === false && <span>Hours: verify locally</span>
            )}
          </div>

          <ExternalLinksBar
            links={bookingLinks}
            imageSearchUrl={imageSearchUrl}
            className="mt-2"
          />
        </ItemContent>
      </Item>
    </div>
  );
}
