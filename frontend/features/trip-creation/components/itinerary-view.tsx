'use client';

import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CalendarDays,
  Car,
  CheckCircle2,
  Clock,
  Compass,
  Edit2,
  MapPin,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Tag,
  Trash2,
  Wallet,
} from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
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
import { Textarea } from '@/components/ui/textarea';
import {
  activityTypeLabel,
  formatActivityDuration,
  formatActivityTime,
  mapItineraryResponse,
} from '@/features/trip-creation/services/itinerary-mapping';
import {
  formatResearchMoney,
  googleImagesSearchUrl,
  researchViewState,
} from '@/features/trip-creation/services/research-mapping';
import {
  deleteItineraryActivity,
  getActiveItinerary,
  getLatestItineraryJob,
  startItineraryGeneration,
  submitAttractionReview,
  updateItineraryActivity,
} from '@/features/trip-creation/services/trip-api';
import type { ResearchState } from '@/features/trip-creation/types';
import type {
  Itinerary,
  ItineraryActivity,
  ItineraryJob,
} from '@/features/trip-creation/types/itinerary';
import { AttractionReviewCard } from './attraction-review-card';
import { EntityImage, ExternalLinksBar } from './entity-image';

interface ItineraryViewProps {
  tripId: string | null;
  guestSessionId: string | null;
  research: ResearchState;
  loading?: boolean;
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
  onGoToChat,
}: ItineraryViewProps) {
  const { hasResult } = researchViewState(research);
  const destination = research.result?.destination || 'your destination';

  const [itinerary, setItinerary] = useState<Itinerary | null>(null);
  const [job, setJob] = useState<ItineraryJob | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(
    Boolean(tripId && guestSessionId)
  );
  const [isStartingJob, setIsStartingJob] = useState<boolean>(false);
  const [isSubmittingReview, setIsSubmittingReview] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedDayNumber, setSelectedDayNumber] = useState<number>(1);
  const [reloadKey, setReloadKey] = useState<number>(0);

  const [editingActivity, setEditingActivity] =
    useState<ItineraryActivity | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editStartTime, setEditStartTime] = useState('');
  const [editEndTime, setEditEndTime] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [isSavingEdit, setIsSavingEdit] = useState(false);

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
        const [itinData, jobData] = await Promise.all([
          getActiveItinerary(tripId, guestSessionId),
          getLatestItineraryJob(tripId, guestSessionId).catch(() => null),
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

        setJob(jobData);
      } catch {
        if (!cancelled) {
          setError('Could not load the itinerary. Please try again.');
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
  }, [tripId, guestSessionId, reloadKey]);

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
          const newItin = await getActiveItinerary(tripId, guestSessionId);
          if (newItin) {
            const mapped = mapItineraryResponse(newItin);
            setItinerary(mapped);
            if (mapped.days.length > 0) {
              setSelectedDayNumber(mapped.days[0].dayNumber);
            }
          }
        }
      } catch {
        // Silent poll error; retries on next tick
      }
    }, 2500);

    return () => {
      isPolling = false;
      clearInterval(interval);
    };
  }, [tripId, guestSessionId, jobStatus]);

  const handleStartGeneration = async () => {
    if (!tripId || !guestSessionId) return;
    setIsStartingJob(true);
    setError(null);
    try {
      const newJob = await startItineraryGeneration(tripId, guestSessionId);
      setJob(newJob);
      setItinerary(null);
    } catch {
      setError('Could not start itinerary generation. Please try again.');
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
    } catch {
      setError('Failed to submit attraction choices. Please try again.');
    } finally {
      setIsSubmittingReview(false);
    }
  };

  const handleOpenEdit = (activity: ItineraryActivity) => {
    setEditingActivity(activity);
    setEditTitle(activity.title);
    setEditStartTime(activity.startTime ?? '');
    setEditEndTime(activity.endTime ?? '');
    setEditDescription(activity.description ?? '');
  };

  const handleSaveEdit = async () => {
    if (!tripId || !guestSessionId || !itinerary || !editingActivity) return;
    setIsSavingEdit(true);
    try {
      await updateItineraryActivity(
        tripId,
        itinerary.id,
        editingActivity.id,
        guestSessionId,
        {
          title: editTitle.trim() || editingActivity.title,
          start_time: editStartTime.trim() || null,
          end_time: editEndTime.trim() || null,
          description: editDescription.trim() || null,
        }
      );
      setEditingActivity(null);
      setReloadKey((k) => k + 1);
    } catch {
      setError('Could not save activity changes. Please try again.');
    } finally {
      setIsSavingEdit(false);
    }
  };

  const handleDeleteActivity = async (activityId: string) => {
    if (!tripId || !guestSessionId || !itinerary) return;
    try {
      await deleteItineraryActivity(
        tripId,
        itinerary.id,
        activityId,
        guestSessionId
      );
      setReloadKey((k) => k + 1);
    } catch {
      setError('Could not remove activity. Please try again.');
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
    number | undefined;

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="bg-background border-border flex shrink-0 flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-lg font-bold">Itinerary</h2>
          <p className="text-muted-foreground text-sm">
            A practical day-by-day plan organized by area and realistic pacing
          </p>
        </div>
        {itinerary && hasResult && !isJobRunning && !isAwaitingReview && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isStartingJob}
            onClick={handleStartGeneration}
            className="shrink-0 gap-1.5"
          >
            <RefreshCw className="size-3.5" />
            {isStartingJob ? 'Starting...' : 'Regenerate itinerary'}
          </Button>
        )}
      </div>

      <div className="min-h-0 min-w-0 flex-1 overflow-y-auto p-4">
        {error && (
          <Alert
            variant="destructive"
            className="mx-auto mb-4 w-full max-w-3xl"
          >
            <AlertTitle>Itinerary could not be updated</AlertTitle>
            <AlertDescription className="flex items-center justify-between gap-4">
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
          <div className="mx-auto flex w-full min-w-0 max-w-3xl flex-col gap-6 pb-12">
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
                    {itinerary.isActive && (
                      <Badge variant="outline">Active</Badge>
                    )}
                  </div>
                </div>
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
                      <Badge variant="outline">
                        {selectedDay.activities.length} planned
                      </Badge>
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
                          destination={destination}
                          onEdit={() => handleOpenEdit(activity)}
                          onDelete={() => handleDeleteActivity(activity.id)}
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

      <Dialog
        open={editingActivity !== null}
        onOpenChange={(open) => {
          if (!open) setEditingActivity(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit activity</DialogTitle>
          </DialogHeader>
          <div className="flex flex-col gap-3 py-2">
            <div className="flex flex-col gap-1">
              <label htmlFor="edit-title" className="text-xs font-medium">
                Title
              </label>
              <Input
                id="edit-title"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1">
                <label htmlFor="edit-start" className="text-xs font-medium">
                  Start time (HH:MM)
                </label>
                <Input
                  id="edit-start"
                  value={editStartTime}
                  onChange={(e) => setEditStartTime(e.target.value)}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label htmlFor="edit-end" className="text-xs font-medium">
                  End time (HH:MM)
                </label>
                <Input
                  id="edit-end"
                  value={editEndTime}
                  onChange={(e) => setEditEndTime(e.target.value)}
                />
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="edit-desc" className="text-xs font-medium">
                Notes / description
              </label>
              <Textarea
                id="edit-desc"
                rows={3}
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setEditingActivity(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              disabled={isSavingEdit}
              onClick={handleSaveEdit}
            >
              {isSavingEdit ? 'Saving...' : 'Save changes'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function ActivityItem({
  activity,
  index,
  destination,
  onEdit,
  onDelete,
}: {
  activity: ItineraryActivity;
  index: number;
  destination: string;
  onEdit: () => void;
  onDelete: () => void;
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
    boolean | undefined;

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
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="secondary" className="text-[11px]">
                {activityTypeLabel(activity.activityType)}
              </Badge>
              {activity.isCustom && (
                <Badge variant="outline" className="text-[11px]">
                  Custom
                </Badge>
              )}
              {activity.isManuallyEdited && (
                <Badge variant="outline" className="text-[11px]">
                  Edited
                </Badge>
              )}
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
