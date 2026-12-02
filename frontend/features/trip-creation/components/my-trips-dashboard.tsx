'use client';

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useTheme } from 'next-themes';
import {
  Archive,
  ArrowRight,
  Calendar,
  CheckCircle2,
  Compass,
  FolderKanban,
  KeyRound,
  LogIn,
  LogOut,
  MapPin,
  Monitor,
  Moon,
  MoreVertical,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Settings,
  SlidersHorizontal,
  Sun,
  Trash2,
  User,
  Users,
  Wallet,
} from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import {
  clearServerGuestSession,
  clearStoredTripId,
  createTrip,
  deleteTrip,
  getGuestSessionStatus,
  getStoredGuestSessionId,
  listTrips,
  patchTripRequirements,
  storeGuestSessionId,
  TripApiError,
  updateTripLifecycle,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import { GuestClaimPrompt } from '@/features/auth/components/guest-claim-prompt';
import { authClient, clearAuthTokenCache } from '@/lib/auth/client';
import {
  buildCacheOwnerKey,
  clearAllTripCaches,
  getCachedTripList,
  removeTripFromCache,
  setCachedTripList,
  setCachedTripWorkspace,
} from '@/features/trip-creation/services/trip-cache';
import { mapTripListResponse } from '@/features/trip-creation/services/trip-mapping';
import {
  clearOperationNotificationsForSession,
  notifySignedOut,
  notifyTripDeleted,
  notifyTripLifecycleUpdated,
} from '@/features/trip-creation/services/operation-notifications';
import { notify } from '@/lib/notifications';
import {
  workspaceHref,
  type TripLifecycleStatus,
  type TripListResult,
  type TripSummary,
} from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

type LifecycleFilter = 'all' | 'active' | 'older';
type SortOption = 'updated_desc' | 'created_desc' | 'created_asc' | 'name_asc';

const SORT_LABELS: Record<SortOption, string> = {
  updated_desc: 'Recently updated',
  created_desc: 'Newest created',
  created_asc: 'Oldest created',
  name_asc: 'Name (A–Z)',
};

const noopSubscribe = () => () => {};

function formatShortDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function progressLabel(status: TripSummary['status']): string {
  switch (status) {
    case 'collecting':
      return 'Gathering details';
    case 'awaiting_confirmation':
      return 'Awaiting confirmation';
    case 'collecting_optional':
    case 'confirmed':
      return 'Confirmed';
    case 'ready_for_research':
      return 'Research ready';
    default:
      return 'In progress';
  }
}

export interface MyTripsDashboardProps {
  initialData?: TripListResult | null;
}

export function MyTripsDashboard({
  initialData = null,
}: MyTripsDashboardProps) {
  const router = useRouter();
  const { theme, setTheme } = useTheme();
  const mounted = useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false
  );

  const [guestSessionId, setGuestSessionId] = useState<string | null>(null);
  const { data: sessionData, isPending: isSessionPending } =
    authClient.useSession();
  const sessionUser = sessionData?.user ?? null;
  const sessionUserId = sessionUser?.id ?? null;
  const isAuthenticated = Boolean(sessionUser);
  const resolvedOwnerKey = buildCacheOwnerKey({
    userId: sessionUserId,
    guestSessionId,
  });
  const prevOwnerKeyRef = useRef<string>('');
  const [trips, setTrips] = useState<TripSummary[]>(initialData?.trips ?? []);
  const [loading, setLoading] = useState(!initialData);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [filter, setFilter] = useState<LifecycleFilter>('all');
  const [sort, setSort] = useState<SortOption>('updated_desc');
  const [creatingTrip, setCreatingTrip] = useState(false);
  const [busyTripId, setBusyTripId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TripSummary | null>(null);
  const [editTarget, setEditTarget] = useState<TripSummary | null>(null);
  const [editDeparture, setEditDeparture] = useState('');
  const [editDestination, setEditDestination] = useState('');
  const [savingEdit, setSavingEdit] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [isSigningOut, setIsSigningOut] = useState(false);
  const [failedImages, setFailedImages] = useState<Record<string, boolean>>({});

  const fetchTrips = useCallback(
    async (
      ownerKey: string,
      sessionId: string | null,
      signal?: AbortSignal
    ) => {
      try {
        const res = await listTrips(sessionId, { limit: 100, signal });
        const mapped = mapTripListResponse(res);
        setCachedTripList(ownerKey, mapped);
        setTrips(mapped.trips);
        setError(null);
      } catch (err) {
        if (err instanceof TripApiError && err.code === 'aborted') {
          return;
        }
        setError(userFacingApiError(err));
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    if (initialData || isSessionPending) {
      return;
    }

    const controller = new AbortController();
    const hydrate = async () => {
      await Promise.resolve();
      if (controller.signal.aborted) return;

      let activeGuestId = isAuthenticated ? null : getStoredGuestSessionId();
      if (!isAuthenticated && !activeGuestId) {
        const status = await getGuestSessionStatus();
        if (controller.signal.aborted) return;
        activeGuestId = status.active ? status.guest_session_id : null;
      }

      if (!isAuthenticated && !activeGuestId) {
        router.replace('/login?next=%2Fmy-trips');
        return;
      }

      const nextOwnerKey = buildCacheOwnerKey({
        userId: sessionUserId,
        guestSessionId: activeGuestId,
      });
      if (!nextOwnerKey) {
        return;
      }

      if (prevOwnerKeyRef.current !== nextOwnerKey) {
        prevOwnerKeyRef.current = nextOwnerKey;
        setTrips([]);
        setError(null);
        setLoading(true);
      }

      setGuestSessionId(activeGuestId);
      const cached = getCachedTripList(nextOwnerKey);
      if (cached) {
        setTrips(cached.trips);
        setLoading(false);
      }
      await fetchTrips(nextOwnerKey, activeGuestId, controller.signal);
    };
    void hydrate();
    return () => controller.abort();
  }, [
    fetchTrips,
    initialData,
    isAuthenticated,
    isSessionPending,
    router,
    sessionUserId,
  ]);

  const handleRetry = useCallback(() => {
    const activeGuestId = isAuthenticated
      ? null
      : (guestSessionId ?? getStoredGuestSessionId());
    const ownerKey = buildCacheOwnerKey({
      userId: sessionUserId,
      guestSessionId: activeGuestId,
    });
    if (!ownerKey || (!isAuthenticated && !activeGuestId)) {
      router.replace('/login?next=%2Fmy-trips');
      return;
    }
    setLoading(true);
    setError(null);
    void fetchTrips(ownerKey, activeGuestId);
  }, [fetchTrips, guestSessionId, isAuthenticated, router, sessionUserId]);

  const handleCreateTrip = useCallback(async () => {
    if (creatingTrip || isSessionPending) return;
    setCreatingTrip(true);
    try {
      const existing = isAuthenticated
        ? null
        : (guestSessionId ?? getStoredGuestSessionId());
      const created = await createTrip(existing);
      const nextSession = created.trip.guest_session_id;
      if (!isAuthenticated && nextSession) {
        storeGuestSessionId(nextSession);
        setGuestSessionId(nextSession);
      }
      const ownerKey = buildCacheOwnerKey({
        userId: sessionUserId,
        guestSessionId: nextSession,
      });
      if (ownerKey) {
        setCachedTripWorkspace(ownerKey, created.trip.id, {
          tripState: {
            trip: created.trip,
            messages: created.messages,
            next_question: created.next_question,
            ai_notice: null,
            active_proposal: null,
          },
        });
      }
      router.push(workspaceHref('overview', created.trip.id));
    } catch (err) {
      notify.error({
        title: 'Could not create trip',
        description: userFacingApiError(err),
      });
    } finally {
      setCreatingTrip(false);
    }
  }, [
    creatingTrip,
    guestSessionId,
    isAuthenticated,
    isSessionPending,
    router,
    sessionUserId,
  ]);

  const handleLifecycleChange = useCallback(
    async (trip: TripSummary, nextLifecycle: TripLifecycleStatus) => {
      const activeGuestId = isAuthenticated
        ? null
        : (guestSessionId ?? getStoredGuestSessionId());
      const ownerKey = buildCacheOwnerKey({
        userId: sessionUserId,
        guestSessionId: activeGuestId,
      });
      if ((!isAuthenticated && !activeGuestId) || !ownerKey || busyTripId) {
        return;
      }
      setBusyTripId(trip.id);
      try {
        await updateTripLifecycle(trip.id, activeGuestId, nextLifecycle);
        setTrips((prev) => {
          const next = prev.map((item) =>
            item.id === trip.id
              ? {
                  ...item,
                  lifecycleStatus: nextLifecycle,
                  updatedAt: new Date().toISOString(),
                }
              : item
          );
          const activeCount = next.filter(
            (t) => t.lifecycleStatus === 'active'
          ).length;
          setCachedTripList(ownerKey, {
            trips: next,
            total: next.length,
            activeCount,
            olderCount: next.length - activeCount,
          });
          return next;
        });
        notifyTripLifecycleUpdated(trip.displayName, nextLifecycle, trip.id);
      } catch (err) {
        notify.error({
          title: 'Could not update trip status',
          description: userFacingApiError(err),
        });
      } finally {
        setBusyTripId(null);
      }
    },
    [busyTripId, guestSessionId, isAuthenticated, sessionUserId]
  );

  const handleConfirmDelete = useCallback(async () => {
    const target = deleteTarget;
    const activeGuestId = isAuthenticated
      ? null
      : (guestSessionId ?? getStoredGuestSessionId());
    const ownerKey = buildCacheOwnerKey({
      userId: sessionUserId,
      guestSessionId: activeGuestId,
    });
    if (
      !target ||
      (!isAuthenticated && !activeGuestId) ||
      !ownerKey ||
      busyTripId
    ) {
      return;
    }
    setBusyTripId(target.id);
    try {
      await deleteTrip(target.id, activeGuestId);
      removeTripFromCache(ownerKey, target.id);
      clearOperationNotificationsForSession(target.id);
      setTrips((prev) => prev.filter((item) => item.id !== target.id));
      notifyTripDeleted(target.displayName, target.id);
      setDeleteTarget(null);
    } catch (err) {
      notify.error({
        title: 'Could not delete trip',
        description: userFacingApiError(err),
      });
    } finally {
      setBusyTripId(null);
    }
  }, [
    busyTripId,
    deleteTarget,
    guestSessionId,
    isAuthenticated,
    sessionUserId,
  ]);

  const openEditDialog = useCallback((trip: TripSummary) => {
    setEditTarget(trip);
    setEditDeparture(trip.departureLocation ?? '');
    setEditDestination(trip.destination ?? '');
  }, []);

  const handleSaveEdit = useCallback(async () => {
    const target = editTarget;
    const activeGuestId = isAuthenticated
      ? null
      : (guestSessionId ?? getStoredGuestSessionId());
    const ownerKey = buildCacheOwnerKey({
      userId: sessionUserId,
      guestSessionId: activeGuestId,
    });
    if (
      !target ||
      (!isAuthenticated && !activeGuestId) ||
      !ownerKey ||
      savingEdit
    ) {
      return;
    }
    setSavingEdit(true);
    try {
      const updatedState = await patchTripRequirements(
        target.id,
        activeGuestId,
        {
          departure_location: editDeparture.trim() || null,
          destination: editDestination.trim() || null,
        }
      );
      setCachedTripWorkspace(ownerKey, target.id, { tripState: updatedState });
      await fetchTrips(ownerKey, activeGuestId);
      setEditTarget(null);
      notify.success({
        title: 'Trip details updated',
        description: updatedState.trip.display_name ?? target.displayName,
        dedupeKey: `trip:edit:${target.id}:${updatedState.trip.updated_at}`,
      });
    } catch (err) {
      notify.error({
        title: 'Could not update trip details',
        description: userFacingApiError(err),
      });
    } finally {
      setSavingEdit(false);
    }
  }, [
    editDeparture,
    editDestination,
    editTarget,
    fetchTrips,
    guestSessionId,
    isAuthenticated,
    savingEdit,
    sessionUserId,
  ]);

  const handleSignOut = useCallback(async () => {
    if (isSigningOut) return;
    setIsSigningOut(true);
    setAccountOpen(false);
    try {
      if (isAuthenticated) {
        await authClient.signOut().catch(() => null);
      } else {
        await clearServerGuestSession();
      }
    } finally {
      clearAuthTokenCache();
      clearAllTripCaches();
      clearOperationNotificationsForSession();
      clearStoredTripId();
      setTrips([]);
      setGuestSessionId(null);
      notifySignedOut();
      setIsSigningOut(false);
      router.replace('/login');
    }
  }, [isAuthenticated, isSigningOut, router]);

  const filteredAndSorted = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    const filtered = trips.filter((trip) => {
      if (filter === 'active' && trip.lifecycleStatus !== 'active') {
        return false;
      }
      if (filter === 'older' && trip.lifecycleStatus === 'active') {
        return false;
      }
      if (!query) return true;
      return (
        trip.displayName.toLowerCase().includes(query) ||
        (trip.destination ?? '').toLowerCase().includes(query) ||
        (trip.departureLocation ?? '').toLowerCase().includes(query)
      );
    });

    return [...filtered].sort((a, b) => {
      if (sort === 'name_asc') {
        return a.displayName.localeCompare(b.displayName);
      }
      if (sort === 'created_desc') {
        return (
          new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
        );
      }
      if (sort === 'created_asc') {
        return (
          new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime()
        );
      }
      return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
    });
  }, [filter, searchQuery, sort, trips]);

  const activeTrips = useMemo(
    () => filteredAndSorted.filter((t) => t.lifecycleStatus === 'active'),
    [filteredAndSorted]
  );
  const olderTrips = useMemo(
    () => filteredAndSorted.filter((t) => t.lifecycleStatus !== 'active'),
    [filteredAndSorted]
  );

  const hasFilters = Boolean(searchQuery.trim()) || filter !== 'all';

  if (
    !initialData &&
    (isSessionPending || (!isAuthenticated && !guestSessionId))
  ) {
    return (
      <div className="bg-background flex min-h-dvh flex-col items-center justify-center gap-3 p-6 text-center">
        <Spinner className="size-6" />
        <p className="text-muted-foreground text-sm">Checking your session…</p>
      </div>
    );
  }

  return (
    <div className="bg-background min-h-dvh">
      <header className="border-border bg-background/90 sticky top-0 z-30 border-b backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link href="/" className="flex items-center gap-2.5">
              <span className="bg-accent flex size-9 items-center justify-center rounded-full text-white">
                <Compass size={20} />
              </span>
              <span className="text-lg font-bold tracking-tight">
                PlanMyTravel<span className="text-accent">.</span>
              </span>
            </Link>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              aria-label="Settings"
              onClick={() => setSettingsOpen(true)}
              className="shrink-0 whitespace-nowrap"
            >
              <Settings size={16} />
              <span className="hidden sm:inline">Settings</span>
            </Button>

            {!isAuthenticated && (
              <Link
                href="/login?next=%2Fmy-trips"
                className="border-border hover:bg-muted inline-flex h-8 shrink-0 items-center justify-center rounded-lg border px-3 text-xs font-medium whitespace-nowrap transition-colors"
              >
                Sign in
              </Link>
            )}

            <Button
              type="button"
              size="sm"
              variant="ghost"
              aria-label="Account"
              onClick={() => setAccountOpen(true)}
              className="shrink-0 whitespace-nowrap"
            >
              <User size={16} />
              <span className="hidden max-w-36 truncate sm:inline">
                {isAuthenticated
                  ? sessionUser?.name?.trim() ||
                    sessionUser?.email?.trim() ||
                    'Account'
                  : 'Guest'}
              </span>
            </Button>

            <Button
              type="button"
              size="sm"
              onClick={handleCreateTrip}
              disabled={creatingTrip}
              className="shrink-0 whitespace-nowrap"
            >
              <Plus size={16} />
              {creatingTrip ? 'Creating...' : 'New trip'}
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-8 px-4 py-8 sm:px-6">
        <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">
              My Trips
            </h1>
            <p className="text-muted-foreground mt-1 text-sm">
              Each trip keeps its own assistant conversation, destination
              research, selected attractions, itinerary versions, and budget.
            </p>
          </div>
        </div>

        {sessionUser?.id && (
          <GuestClaimPrompt
            userId={sessionUser.id}
            variant="banner"
            onClaimCompleted={() => {
              if (resolvedOwnerKey) {
                void fetchTrips(resolvedOwnerKey, null);
              }
            }}
          />
        )}

        {/* Search, Filter & Sort Toolbar */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1 sm:max-w-sm">
            <Search
              size={16}
              className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 -translate-y-1/2"
            />
            <Input
              type="search"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="Search by departure, destination, or trip..."
              aria-label="Search trips"
              className="pl-9"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div
              role="group"
              aria-label="Filter trips by lifecycle"
              className="border-border bg-muted/40 inline-flex items-center rounded-xl border p-1"
            >
              {(
                [
                  { id: 'all', label: 'All' },
                  { id: 'active', label: 'Active' },
                  { id: 'older', label: 'Older' },
                ] as const
              ).map((option) => (
                <button
                  key={option.id}
                  type="button"
                  onClick={() => setFilter(option.id)}
                  className={cn(
                    'rounded-lg px-3 py-1 text-xs font-medium transition-colors',
                    filter === option.id
                      ? 'bg-background text-foreground shadow-xs'
                      : 'text-muted-foreground hover:text-foreground'
                  )}
                >
                  {option.label}
                </button>
              ))}
            </div>

            <DropdownMenu>
              <DropdownMenuTrigger
                render={<Button type="button" variant="outline" size="sm" />}
              >
                <SlidersHorizontal size={14} />
                {SORT_LABELS[sort]}
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {(Object.keys(SORT_LABELS) as SortOption[]).map((key) => (
                  <DropdownMenuItem key={key} onClick={() => setSort(key)}>
                    {SORT_LABELS[key]}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        {/* Loading State */}
        {loading && (
          <div className="space-y-8" aria-label="Loading trips">
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {[0, 1, 2].map((i) => (
                <Card key={i} className="overflow-hidden">
                  <Skeleton className="h-36 w-full rounded-none" />
                  <CardHeader>
                    <Skeleton className="h-5 w-40" />
                    <Skeleton className="h-4 w-28" />
                  </CardHeader>
                  <CardFooter>
                    <Skeleton className="h-9 w-full rounded-xl" />
                  </CardFooter>
                </Card>
              ))}
            </div>
          </div>
        )}

        {/* Error State */}
        {!loading && error && (
          <Alert variant="destructive">
            <AlertTitle>Could not load your trips</AlertTitle>
            <AlertDescription className="mt-2 flex flex-wrap items-center justify-between gap-3">
              <span>{error}</span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={handleRetry}
              >
                Retry
              </Button>
            </AlertDescription>
          </Alert>
        )}

        {/* Totally Empty Dashboard */}
        {!loading && !error && trips.length === 0 && (
          <Card className="border-dashed py-12 text-center">
            <CardContent className="mx-auto max-w-md space-y-4">
              <div className="bg-accent-soft text-accent mx-auto flex size-12 items-center justify-center rounded-2xl">
                <FolderKanban size={22} />
              </div>
              <div className="space-y-1.5">
                <h2 className="text-lg font-semibold">No trips yet</h2>
                <p className="text-muted-foreground text-sm">
                  Start planning your first trip with our conversational AI
                  travel assistant.
                </p>
              </div>
              <Button
                type="button"
                onClick={handleCreateTrip}
                disabled={creatingTrip}
              >
                <Plus size={16} />
                {creatingTrip ? 'Creating...' : 'Plan your first trip'}
              </Button>
            </CardContent>
          </Card>
        )}

        {/* Search/Filter No Match */}
        {!loading &&
          !error &&
          trips.length > 0 &&
          filteredAndSorted.length === 0 &&
          hasFilters && (
            <Card className="border-dashed py-10 text-center">
              <CardContent className="mx-auto max-w-md space-y-3">
                <h2 className="text-base font-semibold">
                  No trips match your search or filter
                </h2>
                <p className="text-muted-foreground text-sm">
                  Try clearing your search terms or switching the lifecycle
                  filter.
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSearchQuery('');
                    setFilter('all');
                  }}
                >
                  Clear filters
                </Button>
              </CardContent>
            </Card>
          )}

        {/* Hybrid Dashboard: Active Trips Cards + Older Trips List */}
        {!loading && !error && filteredAndSorted.length > 0 && (
          <div className="space-y-10">
            {filter !== 'older' && (
              <section
                aria-labelledby="active-trips-heading"
                className="space-y-4"
              >
                <div className="flex items-center justify-between">
                  <h2
                    id="active-trips-heading"
                    className="text-base font-semibold tracking-tight"
                  >
                    Active trips ({activeTrips.length})
                  </h2>
                </div>

                {activeTrips.length === 0 ? (
                  <Card className="border-dashed py-8 text-center">
                    <CardContent className="space-y-3">
                      <p className="text-muted-foreground text-sm">
                        You don&apos;t have any active trips right now.
                      </p>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={handleCreateTrip}
                        disabled={creatingTrip}
                      >
                        <Plus size={14} />
                        Start a new trip
                      </Button>
                    </CardContent>
                  </Card>
                ) : (
                  <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
                    {activeTrips.map((trip) => {
                      const showImage =
                        Boolean(trip.destinationImageUrl) &&
                        !failedImages[trip.id];
                      const busy = busyTripId === trip.id;
                      return (
                        <Card
                          key={trip.id}
                          className="group flex flex-col overflow-hidden transition-shadow hover:shadow-md"
                        >
                          <div className="bg-muted relative h-36 w-full overflow-hidden">
                            {showImage ? (
                              // Destination photos come from diverse researched domains.
                              // eslint-disable-next-line @next/next/no-img-element
                              <img
                                src={trip.destinationImageUrl!}
                                alt={trip.displayName}
                                className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
                                onError={() =>
                                  setFailedImages((prev) => ({
                                    ...prev,
                                    [trip.id]: true,
                                  }))
                                }
                              />
                            ) : (
                              <div className="from-accent/15 via-accent/5 to-background flex h-full w-full items-center justify-center bg-linear-to-br">
                                <Compass size={34} className="text-accent/50" />
                              </div>
                            )}

                            <div className="absolute top-3 right-3 flex items-center gap-1.5">
                              <Badge variant="secondary">
                                {progressLabel(trip.status)}
                              </Badge>
                            </div>
                          </div>

                          <CardHeader className="space-y-2 pb-2">
                            <div className="flex items-start justify-between gap-2">
                              <CardTitle className="line-clamp-1 text-base">
                                {trip.displayName}
                              </CardTitle>

                              <DropdownMenu>
                                <DropdownMenuTrigger
                                  render={
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="icon-sm"
                                      aria-label={`Actions for ${trip.displayName}`}
                                      disabled={busy}
                                    />
                                  }
                                >
                                  <MoreVertical size={15} />
                                </DropdownMenuTrigger>
                                <DropdownMenuContent
                                  className="w-full"
                                  align="end"
                                >
                                  <DropdownMenuItem
                                    onClick={() => openEditDialog(trip)}
                                  >
                                    <Pencil size={14} />
                                    Edit route details
                                  </DropdownMenuItem>
                                  <DropdownMenuItem
                                    onClick={() =>
                                      void handleLifecycleChange(
                                        trip,
                                        'completed'
                                      )
                                    }
                                  >
                                    <CheckCircle2 size={14} />
                                    Mark completed
                                  </DropdownMenuItem>
                                  <DropdownMenuItem
                                    onClick={() =>
                                      void handleLifecycleChange(
                                        trip,
                                        'archived'
                                      )
                                    }
                                  >
                                    <Archive size={14} />
                                    Archive trip
                                  </DropdownMenuItem>
                                  <DropdownMenuSeparator />
                                  <DropdownMenuItem
                                    variant="destructive"
                                    onClick={() => setDeleteTarget(trip)}
                                  >
                                    <Trash2 size={14} />
                                    Delete trip
                                  </DropdownMenuItem>
                                </DropdownMenuContent>
                              </DropdownMenu>
                            </div>

                            <div className="text-muted-foreground space-y-1 text-xs">
                              {(trip.departureLocation || trip.destination) && (
                                <p className="flex items-center gap-1.5 truncate">
                                  <MapPin size={13} className="shrink-0" />
                                  <span>
                                    {trip.departureLocation ||
                                      'Flexible origin'}
                                    {' → '}
                                    {trip.destination ||
                                      'Undecided destination'}
                                  </span>
                                </p>
                              )}
                              {trip.travelDatesLabel && (
                                <p className="flex items-center gap-1.5 truncate">
                                  <Calendar size={13} className="shrink-0" />
                                  <span className="first-letter:uppercase">
                                    {trip.travelDatesLabel}
                                    {trip.durationDays
                                      ? ` (${trip.durationDays}d)`
                                      : ''}
                                  </span>
                                </p>
                              )}
                              <div className="flex flex-wrap items-center gap-3">
                                {trip.travellers != null && (
                                  <span className="inline-flex items-center gap-1">
                                    <Users size={12} />
                                    {trip.travellers}
                                  </span>
                                )}
                                {trip.budgetLabel && (
                                  <span className="inline-flex items-center gap-1">
                                    <Wallet size={12} />
                                    {trip.budgetLabel}
                                  </span>
                                )}
                              </div>
                            </div>
                          </CardHeader>

                          <CardContent className="flex flex-wrap gap-1.5 pt-0 pb-3">
                            {trip.hasResearch && (
                              <Badge variant="outline">Research ready</Badge>
                            )}
                            {trip.hasItinerary && (
                              <Badge variant="outline">
                                {trip.finalizedVersionNumber != null
                                  ? `Finalized v${trip.finalizedVersionNumber}`
                                  : 'Itinerary draft'}
                              </Badge>
                            )}
                          </CardContent>

                          <CardFooter className="border-border mt-auto flex items-center justify-between gap-2 border-t pt-3">
                            <span className="text-muted-foreground text-[11px]">
                              Created {formatShortDate(trip.createdAt)}
                            </span>
                            <Link
                              href={workspaceHref('overview', trip.id)}
                              className="bg-primary text-primary-foreground hover:bg-primary/90 inline-flex h-8 items-center gap-1.5 rounded-xl px-3 text-xs font-medium transition-colors"
                            >
                              Open
                              <ArrowRight size={13} />
                            </Link>
                          </CardFooter>
                        </Card>
                      );
                    })}
                  </div>
                )}
              </section>
            )}

            {filter !== 'active' &&
              (olderTrips.length > 0 || filter === 'older') && (
                <section
                  aria-labelledby="older-trips-heading"
                  className="space-y-3"
                >
                  <h2
                    id="older-trips-heading"
                    className="text-base font-semibold tracking-tight"
                  >
                    Older &amp; completed trips ({olderTrips.length})
                  </h2>

                  {olderTrips.length === 0 ? (
                    <Card className="border-dashed py-6 text-center">
                      <CardContent>
                        <p className="text-muted-foreground text-sm">
                          Completed or archived trips will appear here.
                        </p>
                      </CardContent>
                    </Card>
                  ) : (
                    <div className="border-border bg-card divide-border divide-y rounded-2xl border">
                      {olderTrips.map((trip) => {
                        const busy = busyTripId === trip.id;
                        return (
                          <div
                            key={trip.id}
                            className="flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                          >
                            <div className="min-w-0 space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <Link
                                  href={workspaceHref('overview', trip.id)}
                                  className="hover:text-accent truncate text-sm font-semibold transition-colors"
                                >
                                  {trip.displayName}
                                </Link>
                                <Badge
                                  variant={
                                    trip.lifecycleStatus === 'completed'
                                      ? 'secondary'
                                      : 'outline'
                                  }
                                >
                                  {trip.lifecycleStatus === 'completed'
                                    ? 'Completed'
                                    : 'Archived'}
                                </Badge>
                                {trip.finalizedVersionNumber != null && (
                                  <Badge variant="outline">
                                    v{trip.finalizedVersionNumber}
                                  </Badge>
                                )}
                              </div>
                              <p className="text-muted-foreground truncate text-xs">
                                {trip.travelDatesLabel || 'Dates not set'}
                                {' · '}Created {formatShortDate(trip.createdAt)}
                                {' · '}Updated {formatShortDate(trip.updatedAt)}
                              </p>
                            </div>

                            <div className="flex shrink-0 items-center gap-2">
                              <Link
                                href={workspaceHref('overview', trip.id)}
                                className="border-border hover:bg-muted inline-flex h-8 items-center rounded-xl border px-3 text-xs font-medium transition-colors"
                              >
                                Open
                              </Link>
                              <DropdownMenu>
                                <DropdownMenuTrigger
                                  render={
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="icon-sm"
                                      aria-label={`Actions for ${trip.displayName}`}
                                      disabled={busy}
                                    />
                                  }
                                >
                                  <MoreVertical size={15} />
                                </DropdownMenuTrigger>
                                <DropdownMenuContent align="end">
                                  <DropdownMenuItem
                                    onClick={() =>
                                      void handleLifecycleChange(trip, 'active')
                                    }
                                  >
                                    <RotateCcw size={14} />
                                    Reopen as active
                                  </DropdownMenuItem>
                                  {trip.lifecycleStatus !== 'archived' && (
                                    <DropdownMenuItem
                                      onClick={() =>
                                        void handleLifecycleChange(
                                          trip,
                                          'archived'
                                        )
                                      }
                                    >
                                      <Archive size={14} />
                                      Archive trip
                                    </DropdownMenuItem>
                                  )}
                                  <DropdownMenuSeparator />
                                  <DropdownMenuItem
                                    variant="destructive"
                                    onClick={() => setDeleteTarget(trip)}
                                  >
                                    <Trash2 size={14} />
                                    Delete trip
                                  </DropdownMenuItem>
                                </DropdownMenuContent>
                              </DropdownMenu>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>
              )}
          </div>
        )}
      </main>

      {/* Edit Route Details Dialog */}
      <Dialog
        open={Boolean(editTarget)}
        onOpenChange={(open) => {
          if (!open) setEditTarget(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit trip details</DialogTitle>
            <DialogDescription>
              Update departure location or destination. The trip title updates
              automatically from these fields.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <label
                htmlFor="edit-trip-departure"
                className="text-xs font-medium"
              >
                Departure location
              </label>
              <Input
                id="edit-trip-departure"
                value={editDeparture}
                onChange={(event) => setEditDeparture(event.target.value)}
                placeholder="e.g. Mumbai"
              />
            </div>
            <div className="space-y-1.5">
              <label
                htmlFor="edit-trip-destination"
                className="text-xs font-medium"
              >
                Destination
              </label>
              <Input
                id="edit-trip-destination"
                value={editDestination}
                onChange={(event) => setEditDestination(event.target.value)}
                placeholder="e.g. Delhi"
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setEditTarget(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              onClick={handleSaveEdit}
              disabled={savingEdit}
            >
              {savingEdit ? 'Saving...' : 'Save changes'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Dialog */}
      <Dialog
        open={Boolean(deleteTarget)}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this trip?</DialogTitle>
            <DialogDescription>
              This will permanently remove{' '}
              <span className="text-foreground font-semibold">
                {deleteTarget?.displayName}
              </span>{' '}
              along with its assistant conversation, destination research,
              attraction selections, itinerary versions, and budget data. This
              action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setDeleteTarget(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={handleConfirmDelete}
              disabled={Boolean(busyTripId)}
            >
              {busyTripId ? 'Deleting...' : 'Delete trip'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Settings Dialog */}
      <Dialog open={settingsOpen} onOpenChange={setSettingsOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Settings</DialogTitle>
            <DialogDescription>
              Customize your theme preference across My Trips and workspaces.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="grid grid-cols-3 gap-2">
              <Button
                type="button"
                variant={mounted && theme === 'light' ? 'default' : 'outline'}
                size="sm"
                onClick={() => setTheme('light')}
              >
                <Sun size={14} />
                Light
              </Button>
              <Button
                type="button"
                variant={mounted && theme === 'dark' ? 'default' : 'outline'}
                size="sm"
                onClick={() => setTheme('dark')}
              >
                <Moon size={14} />
                Dark
              </Button>
              <Button
                type="button"
                variant={mounted && theme === 'system' ? 'default' : 'outline'}
                size="sm"
                onClick={() => setTheme('system')}
              >
                <Monitor size={14} />
                System
              </Button>
            </div>
            <div className="border-border space-y-2 border-t pt-3">
              <p className="text-xs font-semibold tracking-wider uppercase">
                AI Providers (BYOK)
              </p>
              <p className="text-muted-foreground text-xs">
                {isAuthenticated
                  ? 'Manage your own Groq and Tavily API keys.'
                  : 'Sign in to configure personal Groq and Tavily API keys.'}
              </p>
              <Link
                href="/settings/providers"
                onClick={() => setSettingsOpen(false)}
                className="border-border hover:bg-muted inline-flex h-9 items-center gap-2 rounded-xl border px-3 text-sm font-medium transition-colors"
              >
                <KeyRound size={14} />
                AI Provider Settings
              </Link>
            </div>
          </div>
          <DialogFooter showCloseButton />
        </DialogContent>
      </Dialog>

      {/* Account Dialog */}
      <Dialog open={accountOpen} onOpenChange={setAccountOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Account &amp; Session</DialogTitle>
            <DialogDescription>
              {isAuthenticated
                ? 'Signed-in trips stay synced to your PlanMyTravel account across refreshes and devices.'
                : 'You are browsing in guest mode. Sign in or create an account to save these trips permanently.'}
            </DialogDescription>
          </DialogHeader>
          <div className="border-border bg-muted/40 space-y-1.5 rounded-xl border p-3.5 text-xs">
            {isAuthenticated ? (
              <>
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-semibold">
                    {sessionUser?.name?.trim() || 'PlanMyTravel Account'}
                  </p>
                  <Badge variant="secondary">Signed in</Badge>
                </div>
                {sessionUser?.email && (
                  <p className="text-muted-foreground">{sessionUser.email}</p>
                )}
              </>
            ) : (
              <>
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-semibold">Guest Travel Session</p>
                  <Badge variant="outline">Guest</Badge>
                </div>
                <p className="text-muted-foreground">
                  Sign in with Google or email to claim guest trips into your
                  account.
                </p>
              </>
            )}
          </div>
          <DialogFooter className="flex-row flex-wrap justify-between gap-2 sm:justify-between">
            {isAuthenticated ? (
              <Link
                href="/settings/providers"
                onClick={() => setAccountOpen(false)}
                className="border-border hover:bg-muted inline-flex h-9 items-center justify-center gap-1.5 rounded-xl border px-3 text-sm font-medium"
              >
                <KeyRound size={14} />
                AI Provider Settings
              </Link>
            ) : (
              <Link
                href="/login?next=%2Fmy-trips"
                onClick={() => setAccountOpen(false)}
                className="bg-primary text-primary-foreground hover:bg-primary/90 flex items-center justify-center gap-2 rounded-full px-3 py-1 text-sm font-medium"
              >
                <LogIn size={14} />
                Sign in
              </Link>
            )}
            <Button
              type="button"
              variant="destructive"
              disabled={isSigningOut}
              onClick={() => void handleSignOut()}
            >
              <LogOut size={14} />
              {isSigningOut
                ? 'Signing out…'
                : isAuthenticated
                  ? 'Sign out'
                  : 'End guest session'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
