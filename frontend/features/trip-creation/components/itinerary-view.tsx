'use client';

import { useCallback, useEffect, useState } from 'react';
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
  formatResearchMoney,
  googleImagesSearchUrl,
  researchViewState,
} from '@/features/trip-creation/services/research-mapping';
import {
  addItineraryActivity,
  approveItineraryProposal,
  createItineraryCheckpoint,
  createItineraryProposal,
  deleteItineraryActivity,
  finalizeItinerary,
  getActiveItinerary,
  getLatestItineraryJob,
  getLatestItineraryProposal,
  listItineraryVersions,
  moveItineraryActivity,
  rejectItineraryProposal,
  reopenItinerary,
  reorderItineraryActivities,
  restoreItineraryVersion,
  reviseItineraryProposal,
  startItineraryGeneration,
  submitAttractionReview,
  updateItineraryActivity,
  updateItineraryDay,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import type { ResearchState } from '@/features/trip-creation/types';
import type {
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
  research: ResearchState;
  loading?: boolean;
  activeProposal?: ItineraryEditProposal | null;
  isApplyingProposal?: boolean;
  isRejectingProposal?: boolean;
  isRevisingProposal?: boolean;
  itineraryVersionKey?: number;
  onProposalCreated?: (proposal: ItineraryEditProposal) => void;
  onApproveProposal?: (proposalId: string) => void | Promise<void>;
  onRejectProposal?: (proposalId: string) => void | Promise<void>;
  onReviseProposal?: (proposalId: string, feedback: string) => void | Promise<void>;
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

export function ItineraryView({
  tripId,
  guestSessionId,
  research,
  loading,
  activeProposal,
  isApplyingProposal = false,
  isRejectingProposal = false,
  isRevisingProposal = false,
  itineraryVersionKey = 0,
  onProposalCreated,
  onApproveProposal,
  onRejectProposal,
  onReviseProposal,
  onItineraryChanged,
  onGoToChat,
}: ItineraryViewProps) {
  const { hasResult } = researchViewState(research);
  const destination = research.result?.destination || 'your destination';

  const [itinerary, setItinerary] = useState<Itinerary | null>(null);
  const [versions, setVersions] = useState<ItineraryVersionSummary[]>([]);
  const [localProposal, setLocalProposal] =
    useState<ItineraryEditProposal | null>(null);
  const [job, setJob] = useState<ItineraryJob | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(
    Boolean(tripId && guestSessionId)
  );
  const [isStartingJob, setIsStartingJob] = useState<boolean>(false);
  const [isSubmittingReview, setIsSubmittingReview] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedDayNumber, setSelectedDayNumber] = useState<number>(1);
  const [reloadKey, setReloadKey] = useState<number>(0);

  // Lifecycle & version history controls
  const [historyOpen, setHistoryOpen] = useState(false);
  const [isTogglingLifecycle, setIsTogglingLifecycle] = useState(false);
  const [isCheckpointing, setIsCheckpointing] = useState(false);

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
  const [isSavingEdit, setIsSavingEdit] = useState(false);

  const displayedProposal =
    activeProposal !== undefined ? activeProposal : localProposal;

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
    if (!tripId || !guestSessionId) {
      return;
    }
    let cancelled = false;

    const load = async () => {
      try {
        const [itinData, jobData, versionsData, latestProposal] =
          await Promise.all([
            getActiveItinerary(tripId, guestSessionId),
            getLatestItineraryJob(tripId, guestSessionId).catch(() => null),
            listItineraryVersions(tripId, guestSessionId).catch(() => []),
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
          if (mapped.days.length > 0) {
            setSelectedDayNumber((prev) =>
              mapped.days.some((d) => d.dayNumber === prev)
                ? prev
                : mapped.days[0].dayNumber
            );
          }
        } else {
          setItinerary(null);
        }

        setVersions(versionsData.map(mapVersionSummary));
        if (activeProposal === undefined) {
          setLocalProposal(
            latestProposal ? mapItineraryProposalResponse(latestProposal) : null
          );
        }
        setJob(jobData);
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
  }, [tripId, guestSessionId, reloadKey, itineraryVersionKey, activeProposal]);

  const jobStatus = job?.status;

  useEffect(() => {
    if (
      !tripId ||
      !guestSessionId ||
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

        if (latestJob.status === 'completed') {
          const [newItin, newVersions] = await Promise.all([
            getActiveItinerary(tripId, guestSessionId),
            listItineraryVersions(tripId, guestSessionId).catch(() => []),
          ]);
          if (newItin) {
            const mapped = mapItineraryResponse(newItin);
            setItinerary(mapped);
            if (mapped.days.length > 0) {
              setSelectedDayNumber(mapped.days[0].dayNumber);
            }
          }
          setVersions(newVersions.map(mapVersionSummary));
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
  }, [tripId, guestSessionId, jobStatus, onItineraryChanged]);

  const handleStartGeneration = async () => {
    if (!tripId || !guestSessionId) return;
    setIsStartingJob(true);
    setError(null);
    try {
      const newJob = await startItineraryGeneration(tripId, guestSessionId);
      setJob(newJob);
      setItinerary(null);
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsStartingJob(false);
    }
  };

  const handleReviewSubmit = async (selections: Record<string, string>) => {
    if (!tripId || !guestSessionId || !job) return;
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
    if (!tripId || !guestSessionId || !itinerary || !trimmed) return;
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

  const handleProposalApprove = async (proposalId: string) => {
    if (onApproveProposal) {
      await onApproveProposal(proposalId);
      setReloadKey((k) => k + 1);
      return;
    }
    if (!tripId || !guestSessionId) return;
    setLocalBusyProposalAction('approve');
    setError(null);
    try {
      const res = await approveItineraryProposal(
        tripId,
        proposalId,
        guestSessionId,
        itinerary?.versionNumber ?? null
      );
      setItinerary(mapItineraryResponse(res.itinerary));
      setLocalProposal(null);
      triggerReload();
    } catch (err) {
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
    if (!tripId || !guestSessionId) return;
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
    if (!tripId || !guestSessionId) return;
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

  const handleSaveCheckpoint = async () => {
    if (!tripId || !guestSessionId || !itinerary) return;
    setIsCheckpointing(true);
    setError(null);
    try {
      const saved = await createItineraryCheckpoint(
        tripId,
        itinerary.id,
        guestSessionId,
        `Manual checkpoint from v${itinerary.versionNumber}`,
        itinerary.versionNumber
      );
      setItinerary(mapItineraryResponse(saved));
      triggerReload();
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsCheckpointing(false);
    }
  };

  const handleRestoreVersion = async (sourceItineraryId: string) => {
    if (!tripId || !guestSessionId) return;
    setError(null);
    const restored = await restoreItineraryVersion(
      tripId,
      sourceItineraryId,
      guestSessionId,
      itinerary?.versionNumber ?? null
    );
    setItinerary(mapItineraryResponse(restored));
    triggerReload();
  };

  const handleToggleFinalized = async () => {
    if (!tripId || !guestSessionId || !itinerary) return;
    setIsTogglingLifecycle(true);
    setError(null);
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
      setItinerary(mapItineraryResponse(updated));
      triggerReload();
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsTogglingLifecycle(false);
    }
  };

  const handleSaveActivityDialog = async (payload: ActivityFormPayload) => {
    if (!tripId || !guestSessionId || !itinerary) return;
    setIsSavingEdit(true);
    setError(null);
    try {
      if (activityDialogMode === 'create') {
        await addItineraryActivity(
          tripId,
          itinerary.id,
          payload.target_day_number,
          guestSessionId,
          {
            title: payload.title,
            activity_type: payload.activity_type,
            start_time: payload.start_time,
            end_time: payload.end_time,
            location_name: payload.location_name,
            cost_amount: payload.cost_amount,
            currency: payload.currency,
            description: payload.description,
            is_custom: true,
            is_must_visit: payload.is_must_visit,
            expected_version_number: itinerary.versionNumber,
          }
        );
      } else if (activityDialogMode === 'edit' && editingActivity) {
        if (payload.target_day_number !== selectedDayNumber) {
          await moveItineraryActivity(
            tripId,
            itinerary.id,
            editingActivity.id,
            guestSessionId,
            {
              target_day_number: payload.target_day_number,
              expected_version_number: itinerary.versionNumber,
            }
          );
          setSelectedDayNumber(payload.target_day_number);
        }
        await updateItineraryActivity(
          tripId,
          itinerary.id,
          editingActivity.id,
          guestSessionId,
          {
            title: payload.title,
            activity_type: payload.activity_type,
            start_time: payload.start_time,
            end_time: payload.end_time,
            location_name: payload.location_name,
            cost_amount: payload.cost_amount,
            currency: payload.currency,
            description: payload.description,
            is_must_visit: payload.is_must_visit,
            expected_version_number: itinerary.versionNumber,
          }
        );
      }
      setActivityDialogMode(null);
      setEditingActivity(null);
      triggerReload();
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsSavingEdit(false);
    }
  };

  const handleSaveDayDialog = async (payload: {
    title: string;
    date: string | null;
    description: string | null;
    notes: string | null;
  }) => {
    if (!tripId || !guestSessionId || !itinerary) return;
    setIsSavingEdit(true);
    setError(null);
    try {
      await updateItineraryDay(
        tripId,
        itinerary.id,
        selectedDayNumber,
        guestSessionId,
        {
          ...payload,
          expected_version_number: itinerary.versionNumber,
        }
      );
      setEditingDayOpen(false);
      triggerReload();
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsSavingEdit(false);
    }
  };

  const handleDeleteActivity = async (activityId: string) => {
    if (!tripId || !guestSessionId || !itinerary) return;
    setError(null);
    try {
      await deleteItineraryActivity(
        tripId,
        itinerary.id,
        activityId,
        guestSessionId
      );
      triggerReload();
    } catch (err) {
      setError(userFacingApiError(err));
    }
  };

  const handleMoveOrder = async (
    dayNumber: number,
    activities: ItineraryActivity[],
    index: number,
    direction: -1 | 1
  ) => {
    if (!tripId || !guestSessionId || !itinerary) return;
    const swapIdx = index + direction;
    if (swapIdx < 0 || swapIdx >= activities.length) return;
    const reordered = [...activities];
    const [moved] = reordered.splice(index, 1);
    reordered.splice(swapIdx, 0, moved);
    setError(null);
    try {
      await reorderItineraryActivities(
        tripId,
        itinerary.id,
        dayNumber,
        guestSessionId,
        reordered.map((a) => a.id),
        itinerary.versionNumber
      );
      triggerReload();
    } catch (err) {
      setError(userFacingApiError(err));
    }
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
    itinerary?.days.find((d) => d.dayNumber === selectedDayNumber) ??
    itinerary?.days[0] ??
    null;

  const isFinalized = itinerary?.status === 'finalized';
  const isAwaitingReview =
    job?.status === 'awaiting_attraction_review' &&
    (job.shortlist?.length ?? 0) > 0;
  const isJobRunning = job !== null && ACTIVE_JOB_STATUSES.has(job.status);

  const dayDetailsMap = (itinerary?.generationMetadata?.day_details ??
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
    }
  >;
  const selectedDayMeta = selectedDay
    ? dayDetailsMap[String(selectedDay.dayNumber)]
    : undefined;
  const budgetMeta = itinerary?.generationMetadata?.budget_analysis as
    | {
        is_within_budget?: boolean | null;
        completeness_status?: string;
        explanation?: string;
        suggestions?: string[];
      }
    | undefined;
  const feasibilityScore = itinerary?.generationMetadata?.feasibility_score as
    | number
    | undefined;

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="bg-background border-border flex shrink-0 flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-lg font-bold">Itinerary</h2>
          <p className="text-muted-foreground text-sm">
            Edit directly or collaborate with AI while preserving your changes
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
                Versions ({versions.length})
              </Button>
            )}
            {!isFinalized && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isCheckpointing}
                onClick={handleSaveCheckpoint}
                className="shrink-0 gap-1.5"
              >
                <BookmarkPlus className="size-3.5" />
                {isCheckpointing ? 'Saving...' : 'Save Checkpoint'}
              </Button>
            )}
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
                  {isTogglingLifecycle ? 'Reopening...' : 'Reopen Itinerary'}
                </>
              ) : (
                <>
                  <Lock className="size-3.5" />
                  {isTogglingLifecycle ? 'Finalizing...' : 'Finalize'}
                </>
              )}
            </Button>
            {hasResult && !isJobRunning && !isAwaitingReview && !isFinalized && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isStartingJob}
                onClick={handleStartGeneration}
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
                Retry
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

        {isAwaitingReview && !itinerary && (
          <div className="mx-auto w-full min-w-0 max-w-4xl pb-10">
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
              <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
                {hasResult ? (
                  <Button
                    type="button"
                    disabled={isStartingJob}
                    onClick={handleStartGeneration}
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

        {itinerary && (
          <div className="mx-auto flex w-full min-w-0 max-w-3xl flex-col gap-5 pb-12">
            {isFinalized && (
              <Alert>
                <Lock className="size-4" />
                <AlertTitle>This itinerary is finalized</AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Direct and AI edits are locked while finalized. Reopen anytime to
                    continue editing without losing version history.
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={isTogglingLifecycle}
                    onClick={handleToggleFinalized}
                  >
                    Reopen Itinerary
                  </Button>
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

            {!isFinalized && (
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
                    {isCreatingProposal ? 'Drafting preview...' : 'Preview AI Edit'}
                  </Button>
                </CardContent>
              </Card>
            )}

            <Card className="w-full overflow-hidden">
              <CardHeader className="pb-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="flex min-w-0 items-center gap-2 break-words text-xl">
                    <Sparkles className="text-accent size-5 shrink-0" />
                    <span className="min-w-0 break-words">{itinerary.title}</span>
                  </CardTitle>
                  <div className="flex max-w-full flex-wrap items-center gap-1.5">
                    {typeof feasibilityScore === 'number' && (
                      <Badge variant="outline">
                        Feasibility {feasibilityScore}/100
                      </Badge>
                    )}
                    <Badge variant="secondary">
                      v{itinerary.versionNumber}
                    </Badge>
                    <Badge
                      variant={itineraryStatusLabel(itinerary.status).variant}
                    >
                      {itineraryStatusLabel(itinerary.status).label}
                    </Badge>
                  </div>
                </div>
                {itinerary.versionSummary && (
                  <p className="text-muted-foreground text-xs">
                    {itinerary.versionSummary}
                  </p>
                )}
                {itinerary.description && (
                  <p className="text-muted-foreground mt-1 text-sm">
                    {itinerary.description}
                  </p>
                )}
              </CardHeader>
              <CardContent className="flex flex-col gap-3 text-xs">
                <div className="flex flex-wrap items-center gap-4">
                  <span className="text-muted-foreground flex items-center gap-1">
                    <CalendarDays className="size-3.5" />
                    {itinerary.daysCount}{' '}
                    {itinerary.daysCount === 1 ? 'day' : 'days'}
                  </span>
                  <span className="text-muted-foreground flex items-center gap-1">
                    <Tag className="size-3.5" />
                    {itinerary.activitiesCount}{' '}
                    {itinerary.activitiesCount === 1
                      ? 'activity'
                      : 'activities'}
                  </span>
                  {itinerary.totalCost !== null && (
                    <span className="text-foreground flex items-center gap-1 font-medium">
                      <Wallet className="size-3.5" />
                      Est.{' '}
                      {formatResearchMoney(
                        itinerary.totalCost,
                        itinerary.currency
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

            {itinerary.days.length > 1 && (
              <div className="flex flex-wrap gap-2">
                {itinerary.days.map((day) => {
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
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <CardTitle className="min-w-0 break-words text-lg">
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
                    <div className="flex shrink-0 flex-col items-end gap-1.5">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <Badge variant="outline">
                          {selectedDay.activities.length} planned
                        </Badge>
                        {!isFinalized && (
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
                          disabled={Boolean(isFinalized)}
                          onEdit={() => {
                            setEditingActivity(activity);
                            setActivityDialogMode('edit');
                          }}
                          onDelete={() => handleDeleteActivity(activity.id)}
                          onMoveUp={() =>
                            void handleMoveOrder(
                              selectedDay.dayNumber,
                              selectedDay.activities,
                              idx,
                              -1
                            )
                          }
                          onMoveDown={() =>
                            void handleMoveOrder(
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

      {itinerary && (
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
            days={itinerary.days}
            defaultCurrency={itinerary.currency}
            isSaving={isSavingEdit}
            onSave={handleSaveActivityDialog}
          />

          <DayEditorDialog
            open={editingDayOpen}
            onOpenChange={setEditingDayOpen}
            day={selectedDay}
            isSaving={isSavingEdit}
            onSave={handleSaveDayDialog}
          />

          {tripId && guestSessionId && (
            <ItineraryVersionDialog
              open={historyOpen}
              onOpenChange={setHistoryOpen}
              tripId={tripId}
              guestSessionId={guestSessionId}
              versions={versions}
              activeVersionId={itinerary.id}
              onRestoreVersion={handleRestoreVersion}
            />
          )}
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
  disabled: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onMoveUp: () => void;
  onMoveDown: () => void;
}) {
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
    (activity.metadata?.travel_from_prev_distance_km as number) || null;
  const travelMode = (activity.metadata?.travel_mode as string) || null;
  const travelDisclaimer =
    (activity.metadata?.travel_disclaimer as string) || null;
  const openingHours = (activity.metadata?.opening_hours as string) || null;
  const hoursVerified = activity.metadata?.opening_hours_verified as
    | boolean
    | undefined;

  return (
    <div className="flex flex-col gap-1.5">
      {transitMins && transitMins > 0 && (
        <div
          title={travelDisclaimer ?? undefined}
          className="text-muted-foreground ml-7 flex flex-wrap items-center gap-1.5 text-[11px]"
        >
          <Car className="size-3" />
          <span>
            ~{transitMins} mins{transitDist ? ` (${transitDist} km)` : ''}{' '}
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
                      activity.currency ?? 'USD'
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
