'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Clock,
  ExternalLink,
  Info,
  Pencil,
  Plus,
  RefreshCw,
  TicketCheck,
  Trash2,
} from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { toast } from '@/components/ui/toast';
import {
  formatResearchDate,
  formatResearchMoney,
  mapEvidenceRefs,
  mapEvidenceSource,
} from '@/features/trip-creation/services/research-mapping';
import {
  buildSourceContext,
  EntityCitations,
} from './inline-citation';
import type { ResearchSource } from '@/features/trip-creation/types';
import {
  createTripBooking,
  deleteTripBooking,
  listTripBookings,
  syncTripBookings,
  TripApiError,
  updateTripBooking,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import type {
  ApiBookingCategory,
  ApiBookingPriceFreshness,
  ApiBookingReadiness,
  ApiBookingStatus,
  ApiCreateBookingRequest,
  ApiTripBooking,
  ApiUpdateBookingRequest,
} from '@/features/trip-creation/types/api';
import { cn } from '@/lib/utils';

const CATEGORY_LABELS: Record<ApiBookingCategory, string> = {
  accommodation: 'Accommodation',
  flights: 'Flights',
  airport_transfers: 'Airport transfers',
  rail_journeys: 'Rail journeys',
  intercity_transport: 'Intercity transport',
  local_transport: 'Local transport',
  other_transport: 'Other transport',
  attractions: 'Attractions & tickets',
  experiences: 'Experiences & tours',
};

const ALL_CATEGORIES: ApiBookingCategory[] = [
  'accommodation',
  'flights',
  'airport_transfers',
  'rail_journeys',
  'intercity_transport',
  'local_transport',
  'other_transport',
  'attractions',
  'experiences',
];

function formatBookingLinkTypeLabel(linkType?: string | null): string | null {
  switch (linkType) {
    case 'direct_booking':
      return 'Direct booking';
    case 'official_provider':
      return 'Official provider';
    case 'search_results':
    case 'search':
      return 'Search results';
    case 'informational':
      return 'Informational';
    default:
      return null;
  }
}

function bookingStatusBadge(status: ApiBookingStatus) {
  switch (status) {
    case 'booked':
      return <Badge variant="default">Booked</Badge>;
    case 'pending':
      return <Badge variant="secondary">Pending</Badge>;
    case 'skipped':
      return <Badge variant="outline">Skipped</Badge>;
    case 'not_required':
      return <Badge variant="outline">Not required</Badge>;
  }
}

function priceFreshnessBadge(status: ApiBookingPriceFreshness) {
  switch (status) {
    case 'verified':
      return <Badge variant="default">Verified price</Badge>;
    case 'estimated':
      return <Badge variant="secondary">Estimated price</Badge>;
    case 'stale':
      return <Badge variant="destructive">Stale price</Badge>;
    case 'unavailable':
      return <Badge variant="outline">Price unavailable</Badge>;
  }
}

interface BookingFormState {
  category: ApiBookingCategory;
  title: string;
  description: string;
  travel_dates_label: string;
  external_provider_name: string;
  external_booking_url: string;
  price_amount: string;
  currency: string;
  price_unit: string;
  booking_reference: string;
  user_notes: string;
}

const EMPTY_FORM: BookingFormState = {
  category: 'accommodation',
  title: '',
  description: '',
  travel_dates_label: '',
  external_provider_name: '',
  external_booking_url: '',
  price_amount: '',
  currency: 'USD',
  price_unit: '',
  booking_reference: '',
  user_notes: '',
};

function formFromBooking(item: ApiTripBooking): BookingFormState {
  return {
    category: item.category,
    title: item.title,
    description: item.description ?? '',
    travel_dates_label: item.travel_dates_label ?? '',
    external_provider_name: item.external_provider_name ?? '',
    external_booking_url: item.external_booking_url ?? '',
    price_amount: item.price_amount != null ? String(item.price_amount) : '',
    currency: item.currency ?? 'USD',
    price_unit: item.price_unit ?? '',
    booking_reference: item.booking_reference ?? '',
    user_notes: item.user_notes ?? '',
  };
}

function isAbortFailure(error: unknown, signal?: AbortSignal): boolean {
  return Boolean(
    signal?.aborted ||
      (error instanceof TripApiError && error.code === 'aborted') ||
      (error as Error)?.name === 'AbortError'
  );
}

export function BookingView({
  tripId,
  guestSessionId,
  isAuthenticated,
  loading: tripLoading,
  onGoToChat,
  initialData = null,
}: {
  tripId: string;
  guestSessionId: string | null;
  isAuthenticated: boolean;
  loading: boolean;
  onGoToChat?: () => void;
  initialData?: {
    bookings: ApiTripBooking[];
    readiness: ApiBookingReadiness;
    fx_disclaimer?: string | null;
  } | null;
}) {
  const hasIdentity = isAuthenticated || Boolean(guestSessionId);
  const [bookings, setBookings] = useState<ApiTripBooking[]>(
    initialData?.bookings ?? []
  );
  const [readiness, setReadiness] = useState<ApiBookingReadiness | null>(
    initialData?.readiness ?? null
  );
  const [fxDisclaimer, setFxDisclaimer] = useState<string | null>(
    initialData?.fx_disclaimer ?? null
  );
  const [sources, setSources] = useState<ResearchSource[]>([]);
  const bookingSourceContext = useMemo(
    () => buildSourceContext(sources),
    [sources]
  );
  const [loading, setLoading] = useState(
    initialData === null && Boolean(tripId && hasIdentity)
  );
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<
    ApiBookingCategory | 'all'
  >('all');

  const [formOpen, setFormOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<ApiTripBooking | null>(null);
  const [formState, setFormState] = useState<BookingFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [savingForm, setSavingForm] = useState(false);

  const [confirmDeleteItem, setConfirmDeleteItem] =
    useState<ApiTripBooking | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadBookings = useCallback(
    async (signal?: AbortSignal) => {
      if (!tripId || !hasIdentity) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const res = await listTripBookings(tripId, guestSessionId, signal);
        if (signal?.aborted) {
          return;
        }
        setBookings(res.bookings);
        setReadiness(res.readiness);
        setFxDisclaimer(res.fx_disclaimer ?? null);
        setSources((res.sources ?? []).map(mapEvidenceSource));
      } catch (err) {
        if (isAbortFailure(err, signal)) {
          return;
        }
        setError(userFacingApiError(err));
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [tripId, guestSessionId, hasIdentity]
  );

  useEffect(() => {
    if (initialData !== null || !tripId || !hasIdentity) {
      return;
    }
    const controller = new AbortController();
    void listTripBookings(tripId, guestSessionId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        setBookings(res.bookings);
        setReadiness(res.readiness);
        setFxDisclaimer(res.fx_disclaimer ?? null);
        setSources((res.sources ?? []).map(mapEvidenceSource));
        setError(null);
        setLoading(false);
      })
      .catch((err) => {
        if (isAbortFailure(err, controller.signal)) {
          return;
        }
        setError(userFacingApiError(err));
        setLoading(false);
      });
    return () => controller.abort();
  }, [guestSessionId, hasIdentity, initialData, tripId]);

  const handleSync = async () => {
    if (!hasIdentity) return;
    setSyncing(true);
    setError(null);
    try {
      const res = await syncTripBookings(tripId, guestSessionId);
      setBookings(res.bookings);
      setReadiness(res.readiness);
      setFxDisclaimer(res.fx_disclaimer ?? null);
      setSources((res.sources ?? []).map(mapEvidenceSource));
      toast.add({
        type: 'success',
        title: 'Booking checklist updated',
        description: `${res.created_count} added, ${res.updated_count} refreshed, ${res.preserved_booked_count} booked item(s) preserved.`,
      });
    } catch (err) {
      const message = userFacingApiError(err);
      setError(message);
      toast.add({
        type: 'error',
        title: 'Could not sync bookings',
        description: message,
      });
    } finally {
      setSyncing(false);
    }
  };

  const handleStatusChange = async (
    item: ApiTripBooking,
    nextStatus: ApiBookingStatus
  ) => {
    setBusyId(item.id);
    try {
      const updated = await updateTripBooking(
        tripId,
        guestSessionId,
        item.id,
        { booking_status: nextStatus }
      );
      setBookings((prev) =>
        prev.map((row) => (row.id === item.id ? updated : row))
      );
      await loadBookings();
    } catch (err) {
      toast.add({
        type: 'error',
        title: 'Status update failed',
        description: userFacingApiError(err),
      });
    } finally {
      setBusyId(null);
    }
  };

  const openCreateDialog = () => {
    setEditingItem(null);
    setFormState(EMPTY_FORM);
    setFormError(null);
    setFormOpen(true);
  };

  const openEditDialog = (item: ApiTripBooking) => {
    setEditingItem(item);
    setFormState(formFromBooking(item));
    setFormError(null);
    setFormOpen(true);
  };

  const handleSubmitForm = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleanTitle = formState.title.trim();
    if (!cleanTitle) {
      setFormError('Title is required.');
      return;
    }

    const parsedPrice = formState.price_amount.trim()
      ? Number(formState.price_amount.trim())
      : null;
    if (
      parsedPrice !== null &&
      (!Number.isFinite(parsedPrice) || parsedPrice < 0)
    ) {
      setFormError('Enter a valid non-negative price amount.');
      return;
    }

    setSavingForm(true);
    setFormError(null);
    try {
      if (editingItem) {
        const payload: ApiUpdateBookingRequest = {
          category: formState.category,
          title: cleanTitle,
          description: formState.description.trim() || null,
          travel_dates_label: formState.travel_dates_label.trim() || null,
          external_provider_name:
            formState.external_provider_name.trim() || null,
          external_booking_url: formState.external_booking_url.trim() || null,
          price_amount: parsedPrice,
          currency: formState.currency.trim() || null,
          price_unit: formState.price_unit.trim() || null,
          booking_reference: formState.booking_reference.trim() || null,
          user_notes: formState.user_notes.trim() || null,
          needs_review: false,
        };
        await updateTripBooking(
          tripId,
          guestSessionId,
          editingItem.id,
          payload
        );
      } else {
        const payload: ApiCreateBookingRequest = {
          category: formState.category,
          title: cleanTitle,
          description: formState.description.trim() || null,
          booking_status: 'pending',
          travel_dates_label: formState.travel_dates_label.trim() || null,
          external_provider_name:
            formState.external_provider_name.trim() || null,
          external_booking_url: formState.external_booking_url.trim() || null,
          price_amount: parsedPrice,
          currency: formState.currency.trim() || null,
          price_unit: formState.price_unit.trim() || null,
          booking_reference: formState.booking_reference.trim() || null,
          user_notes: formState.user_notes.trim() || null,
        };
        await createTripBooking(tripId, guestSessionId, payload);
      }
      setFormOpen(false);
      await loadBookings();
    } catch (err) {
      setFormError(userFacingApiError(err));
    } finally {
      setSavingForm(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDeleteItem) return;
    setDeletingId(confirmDeleteItem.id);
    try {
      await deleteTripBooking(tripId, guestSessionId, confirmDeleteItem.id);
      setConfirmDeleteItem(null);
      await loadBookings();
      toast.add({
        type: 'info',
        title: 'Booking item deleted',
      });
    } catch (err) {
      toast.add({
        type: 'error',
        title: 'Could not delete booking item',
        description: userFacingApiError(err),
      });
    } finally {
      setDeletingId(null);
    }
  };

  const visibleBookings = useMemo(() => {
    if (categoryFilter === 'all') {
      return bookings;
    }
    return bookings.filter((item) => item.category === categoryFilter);
  }, [bookings, categoryFilter]);

  const progressPct = readiness
    ? Math.round(readiness.completion_ratio * 100)
    : 0;

  if (tripLoading || (loading && bookings.length === 0 && !error)) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <div className="text-muted-foreground flex items-center gap-3 text-sm">
          <Spinner />
          Loading booking readiness…
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-heading text-2xl font-bold tracking-tight">
                Booking Readiness
              </h1>
              {readiness && (
                <Badge
                  variant={
                    readiness.readiness_state === 'booking_checklist_complete'
                      ? 'default'
                      : readiness.readiness_state === 'partially_booked'
                        ? 'secondary'
                        : 'outline'
                  }
                >
                  {readiness.status_label}
                </Badge>
              )}
            </div>
            <p className="text-muted-foreground text-sm">
              Track reservations across external provider websites and manage
              your personal booking checklist.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={syncing || !hasIdentity}
              onClick={() => void handleSync()}
            >
              {syncing ? (
                <Spinner className="size-3.5" />
              ) : (
                <RefreshCw size={14} />
              )}
              {syncing ? 'Syncing…' : 'Sync from trip plan'}
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={!hasIdentity}
              onClick={openCreateDialog}
            >
              <Plus size={14} />
              Add booking item
            </Button>
          </div>
        </div>

        {error && (
          <Alert variant="destructive">
            <AlertTriangle className="size-4" />
            <AlertTitle>Unable to load booking checklist</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>{error}</span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void loadBookings()}
              >
                Retry
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {bookings.length === 0 ? (
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <TicketCheck size={18} className="text-accent" />
                No booking requirements generated yet
              </CardTitle>
              <CardDescription>
                Booking requirements are derived automatically from your
                confirmed trip dates, stay details, transport routes, and
                itinerary activities that require advance tickets or
                reservations.
              </CardDescription>
            </CardHeader>
            <CardContent className="text-muted-foreground text-xs leading-relaxed">
              Once research or an itinerary is ready—or whenever you want to
              start tracking reservations manually—sync your trip plan or add a
              booking item below.
            </CardContent>
            <CardFooter className="flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                disabled={syncing || !hasIdentity}
                onClick={() => void handleSync()}
              >
                {syncing && <Spinner className="size-3.5" />}
                Generate from trip plan
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!hasIdentity}
                onClick={openCreateDialog}
              >
                <Plus size={14} />
                Add manual booking
              </Button>
              {onGoToChat && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={onGoToChat}
                >
                  Back to Assistant
                </Button>
              )}
            </CardFooter>
          </Card>
        ) : (
          <>
            {readiness && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-base">
                    <span>Checklist Progress</span>
                    <span className="text-muted-foreground text-xs font-normal">
                      {readiness.booked_count} of {readiness.required_count}{' '}
                      required item(s) marked booked
                    </span>
                  </CardTitle>
                  <CardDescription>{readiness.summary}</CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  {readiness.required_count > 0 && (
                    <Progress
                      value={progressPct}
                      aria-label="Booking completion progress"
                    />
                  )}
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                    <div className="border-border rounded-xl border p-2.5">
                      <p className="text-muted-foreground text-xs">Required</p>
                      <p className="text-lg font-semibold">
                        {readiness.required_count}
                      </p>
                    </div>
                    <div className="border-border rounded-xl border p-2.5">
                      <p className="text-muted-foreground text-xs">Booked</p>
                      <p className="text-lg font-semibold">
                        {readiness.booked_count}
                      </p>
                    </div>
                    <div className="border-border rounded-xl border p-2.5">
                      <p className="text-muted-foreground text-xs">Pending</p>
                      <p className="text-lg font-semibold">
                        {readiness.pending_count}
                      </p>
                    </div>
                    <div className="border-border rounded-xl border p-2.5">
                      <p className="text-muted-foreground text-xs">
                        Skipped / N/A
                      </p>
                      <p className="text-lg font-semibold">
                        {readiness.skipped_count + readiness.not_required_count}
                      </p>
                    </div>
                    <div className="border-border rounded-xl border p-2.5">
                      <p className="text-muted-foreground text-xs">
                        Needs review
                      </p>
                      <p className="text-lg font-semibold">
                        {readiness.needs_review_count}
                      </p>
                    </div>
                  </div>
                  <p className="text-muted-foreground flex items-start gap-1.5 text-xs">
                    <Info size={14} className="mt-0.5 shrink-0" />
                    <span>
                      {readiness.disclaimer} PlanMyTravel never marks an item
                      booked automatically when you visit an external site.
                    </span>
                  </p>
                  {fxDisclaimer && (
                    <p className="text-muted-foreground text-[11px]">
                      {fxDisclaimer}
                    </p>
                  )}
                </CardContent>
              </Card>
            )}

            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                variant={categoryFilter === 'all' ? 'default' : 'outline'}
                onClick={() => setCategoryFilter('all')}
              >
                All ({bookings.length})
              </Button>
              {ALL_CATEGORIES.map((cat) => {
                const count = bookings.filter((b) => b.category === cat).length;
                if (count === 0) return null;
                return (
                  <Button
                    key={cat}
                    type="button"
                    size="sm"
                    variant={categoryFilter === cat ? 'default' : 'outline'}
                    onClick={() => setCategoryFilter(cat)}
                  >
                    {CATEGORY_LABELS[cat]} ({count})
                  </Button>
                );
              })}
            </div>

            <div className="grid gap-4">
              {visibleBookings.map((item) => {
                const isBusy = busyId === item.id;
                const priceDisplay =
                  item.price_amount != null
                    ? formatResearchMoney(item.price_amount, item.currency)
                    : null;
                const convertedDisplay =
                  item.converted_amount != null &&
                  item.display_currency &&
                  item.currency &&
                  item.currency !== item.display_currency
                    ? formatResearchMoney(
                        item.converted_amount,
                        item.display_currency
                      )
                    : null;
                const retrievedLabel = item.price_retrieved_at
                  ? formatResearchDate(item.price_retrieved_at)
                  : null;

                return (
                  <Card
                    key={item.id}
                    className={cn(
                      item.needs_review && 'border-amber-500/60 ring-1 ring-amber-500/30'
                    )}
                  >
                    <CardHeader>
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="outline">
                            {CATEGORY_LABELS[item.category]}
                          </Badge>
                          {bookingStatusBadge(item.booking_status)}
                          {priceFreshnessBadge(item.price_status)}
                          {item.is_manual && (
                            <Badge variant="outline">Manual</Badge>
                          )}
                          {item.needs_review && (
                            <Badge variant="destructive">Needs review</Badge>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <CardTitle className="text-base">
                            {item.title}
                          </CardTitle>
                          <EntityCitations
                            evidenceRefs={mapEvidenceRefs(item.evidence_refs)}
                            sourceMap={bookingSourceContext.sourceMap}
                            citationNumberById={
                              bookingSourceContext.citationNumberById
                            }
                            sourceByNumber={bookingSourceContext.sourceByNumber}
                            showUnsourcedBadge={
                              item.is_manual &&
                              (item.evidence_refs?.length ?? 0) === 0
                            }
                            unsourcedLabel="Manual"
                          />
                        </div>
                        {item.description && (
                          <CardDescription>{item.description}</CardDescription>
                        )}
                      </div>
                    </CardHeader>

                    <CardContent className="space-y-3 text-xs">
                      {item.needs_review && (
                        <Alert variant="destructive">
                          <AlertTriangle className="size-4" />
                          <AlertTitle>Plan change detected</AlertTitle>
                          <AlertDescription>
                            {item.review_reason ||
                              'The underlying trip plan changed. Review this booking and confirm details.'}
                          </AlertDescription>
                        </Alert>
                      )}

                      <div className="flex flex-wrap gap-x-5 gap-y-2">
                        {item.travel_dates_label && (
                          <span className="text-muted-foreground flex items-center gap-1.5">
                            <Calendar size={13} />
                            {item.travel_dates_label}
                          </span>
                        )}
                        {priceDisplay && (
                          <span className="font-medium">
                            {convertedDisplay
                              ? `~${convertedDisplay} (${priceDisplay})`
                              : priceDisplay}
                            {item.conversion_status === 'unavailable' &&
                            item.display_currency &&
                            item.currency &&
                            item.currency !== item.display_currency
                              ? ` (FX to ${item.display_currency} unavailable)`
                              : ''}
                            {item.conversion_status === 'stale'
                              ? ' · stale FX'
                              : ''}
                            {item.price_unit ? ` (${item.price_unit})` : ''}
                            {item.price_source_name
                              ? ` · Source: ${item.price_source_name}`
                              : ''}
                          </span>
                        )}
                        {retrievedLabel && (
                          <span className="text-muted-foreground flex items-center gap-1">
                            <Clock size={13} />
                            Retrieved {retrievedLabel}
                          </span>
                        )}
                      </div>

                      {item.price_assumptions && (
                        <p className="text-muted-foreground">
                          Assumptions: {item.price_assumptions}
                        </p>
                      )}

                      {item.external_booking_url ||
                      item.alternative_links.length > 0 ? (
                        <div className="border-border bg-muted/30 space-y-2 rounded-xl border p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="text-muted-foreground text-[11px]">
                              External provider links — clicking opens a
                              third-party website outside PlanMyTravel.
                            </p>
                            {formatBookingLinkTypeLabel(
                              item.primary_link_type
                            ) && (
                              <Badge variant="outline" className="text-[10px]">
                                {formatBookingLinkTypeLabel(
                                  item.primary_link_type
                                )}
                              </Badge>
                            )}
                          </div>
                          <div className="flex flex-wrap gap-2">
                            {item.external_booking_url && (
                              <a
                                href={item.external_booking_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="bg-primary text-primary-foreground hover:bg-primary/90 inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-xs font-medium"
                              >
                                <ExternalLink size={13} />
                                {item.external_provider_name
                                  ? `Open ${item.external_provider_name}`
                                  : 'Open booking website'}
                              </a>
                            )}
                            {item.alternative_links
                              .filter(
                                (alt) => alt.url !== item.external_booking_url
                              )
                              .slice(0, 4)
                              .map((alt) => {
                                const altTag = formatBookingLinkTypeLabel(
                                  alt.link_type
                                );
                                return (
                                  <a
                                    key={alt.url}
                                    href={alt.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="border-border hover:bg-muted inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium"
                                  >
                                    <ExternalLink size={12} />
                                    {alt.label}
                                    {altTag && (
                                      <span className="text-muted-foreground text-[10px]">
                                        ({altTag})
                                      </span>
                                    )}
                                  </a>
                                );
                              })}
                          </div>
                        </div>
                      ) : (
                        <p className="text-muted-foreground text-xs italic">
                          Booking link unavailable — add a manual provider link
                          or search locally.
                        </p>
                      )}

                      {(item.booking_reference || item.user_notes) && (
                        <div className="border-border space-y-1 rounded-xl border p-3">
                          {item.booking_reference && (
                            <p>
                              <span className="font-semibold">
                                Private reference:
                              </span>{' '}
                              <span className="font-mono">
                                {item.booking_reference}
                              </span>
                            </p>
                          )}
                          {item.user_notes && (
                            <p className="text-muted-foreground">
                              <span className="text-foreground font-semibold">
                                Notes:
                              </span>{' '}
                              {item.user_notes}
                            </p>
                          )}
                        </div>
                      )}

                      <Separator />

                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap gap-1.5">
                          <Button
                            type="button"
                            size="sm"
                            variant={
                              item.booking_status === 'booked'
                                ? 'default'
                                : 'outline'
                            }
                            disabled={isBusy}
                            onClick={() =>
                              void handleStatusChange(item, 'booked')
                            }
                          >
                            <CheckCircle2 size={13} />
                            Mark booked
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant={
                              item.booking_status === 'pending'
                                ? 'secondary'
                                : 'outline'
                            }
                            disabled={isBusy}
                            onClick={() =>
                              void handleStatusChange(item, 'pending')
                            }
                          >
                            Pending
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant={
                              item.booking_status === 'skipped'
                                ? 'secondary'
                                : 'outline'
                            }
                            disabled={isBusy}
                            onClick={() =>
                              void handleStatusChange(item, 'skipped')
                            }
                          >
                            Skip
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant={
                              item.booking_status === 'not_required'
                                ? 'secondary'
                                : 'outline'
                            }
                            disabled={isBusy}
                            onClick={() =>
                              void handleStatusChange(item, 'not_required')
                            }
                          >
                            Not required
                          </Button>
                        </div>

                        <div className="flex items-center gap-1.5">
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            disabled={isBusy}
                            onClick={() => openEditDialog(item)}
                          >
                            <Pencil size={13} />
                            Edit
                          </Button>
                          {item.is_manual && (
                            <Button
                              type="button"
                              size="sm"
                              variant="destructive"
                              disabled={isBusy}
                              onClick={() => setConfirmDeleteItem(item)}
                            >
                              <Trash2 size={13} />
                              Delete
                            </Button>
                          )}
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          </>
        )}
      </div>

      {/* Add / Edit Booking Dialog */}
      <Dialog open={formOpen} onOpenChange={setFormOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {editingItem ? 'Edit booking details' : 'Add manual booking item'}
            </DialogTitle>
            <DialogDescription>
              Booking references and notes stay private to you and are excluded
              from shared links and PDFs.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleSubmitForm(e)} className="space-y-3">
            {formError && (
              <Alert variant="destructive">
                <AlertDescription>{formError}</AlertDescription>
              </Alert>
            )}

            <div className="space-y-1">
              <label
                htmlFor="booking-category"
                className="text-xs font-medium"
              >
                Category
              </label>
              <select
                id="booking-category"
                value={formState.category}
                onChange={(e) =>
                  setFormState((p) => ({
                    ...p,
                    category: e.target.value as ApiBookingCategory,
                  }))
                }
                className="border-border bg-background h-9 w-full rounded-xl border px-3 text-sm"
              >
                {ALL_CATEGORIES.map((cat) => (
                  <option key={cat} value={cat}>
                    {CATEGORY_LABELS[cat]}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1">
              <label htmlFor="booking-title" className="text-xs font-medium">
                Title
              </label>
              <Input
                id="booking-title"
                value={formState.title}
                onChange={(e) =>
                  setFormState((p) => ({ ...p, title: e.target.value }))
                }
                placeholder="e.g., Hotel Park Plaza or Shinkansen Tokyo -> Kyoto"
                required
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <label
                  htmlFor="booking-dates"
                  className="text-xs font-medium"
                >
                  Dates / Timing
                </label>
                <Input
                  id="booking-dates"
                  value={formState.travel_dates_label}
                  onChange={(e) =>
                    setFormState((p) => ({
                      ...p,
                      travel_dates_label: e.target.value,
                    }))
                  }
                  placeholder="e.g., 2026-10-12 to 2026-10-15"
                />
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="booking-provider"
                  className="text-xs font-medium"
                >
                  Provider Name
                </label>
                <Input
                  id="booking-provider"
                  value={formState.external_provider_name}
                  onChange={(e) =>
                    setFormState((p) => ({
                      ...p,
                      external_provider_name: e.target.value,
                    }))
                  }
                  placeholder="e.g., Booking.com, Google Flights"
                />
              </div>
            </div>

            <div className="space-y-1">
              <label htmlFor="booking-url" className="text-xs font-medium">
                External Booking URL (https://...)
              </label>
              <Input
                id="booking-url"
                value={formState.external_booking_url}
                onChange={(e) =>
                  setFormState((p) => ({
                    ...p,
                    external_booking_url: e.target.value,
                  }))
                }
                placeholder="https://www.booking.com/..."
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1">
                <label
                  htmlFor="booking-price"
                  className="text-xs font-medium"
                >
                  Price (optional)
                </label>
                <Input
                  id="booking-price"
                  type="number"
                  min="0"
                  step="0.01"
                  value={formState.price_amount}
                  onChange={(e) =>
                    setFormState((p) => ({
                      ...p,
                      price_amount: e.target.value,
                    }))
                  }
                />
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="booking-currency"
                  className="text-xs font-medium"
                >
                  Currency
                </label>
                <Input
                  id="booking-currency"
                  value={formState.currency}
                  onChange={(e) =>
                    setFormState((p) => ({ ...p, currency: e.target.value }))
                  }
                  placeholder="USD"
                />
              </div>
              <div className="space-y-1">
                <label htmlFor="booking-unit" className="text-xs font-medium">
                  Unit
                </label>
                <Input
                  id="booking-unit"
                  value={formState.price_unit}
                  onChange={(e) =>
                    setFormState((p) => ({ ...p, price_unit: e.target.value }))
                  }
                  placeholder="total / per night"
                />
              </div>
            </div>

            <div className="space-y-1">
              <label htmlFor="booking-ref" className="text-xs font-medium">
                Booking Reference / Confirmation # (private)
              </label>
              <Input
                id="booking-ref"
                value={formState.booking_reference}
                onChange={(e) =>
                  setFormState((p) => ({
                    ...p,
                    booking_reference: e.target.value,
                  }))
                }
                placeholder="Optional confirmation number"
              />
            </div>

            <div className="space-y-1">
              <label htmlFor="booking-notes" className="text-xs font-medium">
                Personal Notes (private)
              </label>
              <Textarea
                id="booking-notes"
                value={formState.user_notes}
                onChange={(e) =>
                  setFormState((p) => ({ ...p, user_notes: e.target.value }))
                }
                placeholder="Check-in window, cancellation deadline, seat preference..."
              />
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={savingForm}
                onClick={() => setFormOpen(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={savingForm}>
                {savingForm && <Spinner className="size-3.5" />}
                {savingForm ? 'Saving…' : 'Save'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Dialog (manual items only) */}
      <Dialog
        open={confirmDeleteItem !== null}
        onOpenChange={(open) => {
          if (!open && !deletingId) setConfirmDeleteItem(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete manual booking item?</DialogTitle>
            <DialogDescription>
              This will permanently remove &ldquo;{confirmDeleteItem?.title}
              &rdquo; from your booking checklist.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={Boolean(deletingId)}
              onClick={() => setConfirmDeleteItem(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={Boolean(deletingId)}
              onClick={() => void handleConfirmDelete()}
            >
              {deletingId && <Spinner className="size-3.5" />}
              {deletingId ? 'Deleting…' : 'Delete item'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
