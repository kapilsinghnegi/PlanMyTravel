'use client';

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Download, Info, Menu, Moon, Share2, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';

import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';
import { TripShareDialog } from '@/features/trip-creation/components/trip-share-dialog';
import { AssistantChat } from '@/features/trip-creation/components/assistant-chat';
import { BookingView } from '@/features/trip-creation/components/booking-view';
import { TripContextPanel } from '@/features/trip-creation/components/trip-context-panel';
import {
  AttractionsView,
  BudgetView,
  ItineraryView,
  ResearchView,
} from '@/features/trip-creation/components/trip-sections';
import {
  apiMessagesToChatMessages,
  apiNextQuestionToQuestion,
  apiRequirementsToProfile,
  apiStatusToCollectionStatus,
  applyOptimisticField,
  mapTripListResponse,
  profileUpdateToPatch,
} from '@/features/trip-creation/services/trip-mapping';
import {
  isResearchActive,
  isResearchOutdated,
  mapResearchJob,
  mapResearchResponse,
} from '@/features/trip-creation/services/research-mapping';
import {
  approveItineraryProposal,
  clearServerGuestSession,
  clearStoredTripId,
  createTrip,
  downloadTripPdf,
  getGuestSessionStatus,
  getLatestResearch,
  getStoredGuestSessionId,
  getTrip,
  listTrips,
  patchTripRequirements,
  refreshResearch,
  rejectItineraryProposal,
  retryResearchCategory,
  reviseItineraryProposal,
  selectResearchBookingOption,
  sendTripMessage,
  sendTripMessageStream,
  startResearch,
  storeGuestSessionId,
  storeTripId,
  triggerBrowserFileDownload,
  TripApiError,
  updateAttractionSelection,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import {
  buildCacheOwnerKey,
  clearAllTripCaches,
  getCachedTripWorkspace,
  invalidateTripListCache,
  setCachedTripList,
  setCachedTripWorkspace,
} from '@/features/trip-creation/services/trip-cache';
import { GuestClaimPrompt } from '@/features/auth/components/guest-claim-prompt';
import { authClient, clearAuthTokenCache } from '@/lib/auth/client';
import { notify } from '@/lib/notifications';
import { mapItineraryProposalResponse } from '@/features/trip-creation/services/itinerary-mapping';
import {
  clearOperationNotificationsForSession,
  notifyProposalApproved,
  notifyProposalApproveFailed,
  notifyResearchStarted,
  notifyResearchStartFailed,
  notifySignedOut,
  observeResearchState,
} from '@/features/trip-creation/services/operation-notifications';
import type {
  ConflictResolutionDecision,
  ItineraryEditProposal,
} from '@/features/trip-creation/types/itinerary';
import { emptyProfile, workspaceHref } from '@/features/trip-creation/types';
import type {
  ApiAINotice,
  ApiTripLifecycleStatus,
  ApiTripState,
  ApiTripStatus,
  AttractionUserState,
  ChatMessage,
  CollectionStatus,
  ResearchState,
  TripProfile,
  TripProfileFieldName,
  TripQuestion,
  TripSummary,
  WorkspaceView,
} from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

const PENDING_PROMPT_STORAGE_PREFIX = 'planmytravel:pending-prompt:';
const RESEARCH_POLL_INTERVAL_MS = 2500;
const EMPTY_RESEARCH: ResearchState = { job: null, result: null };

interface WorkspaceState {
  tripId: string;
  ownerKey: string | null;
  guestSessionId: string | null;
  isAuthenticated: boolean;
  displayName: string;
  lifecycleStatus: ApiTripLifecycleStatus;
  messages: ChatMessage[];
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  isLoading: boolean;
  isSending: boolean;
  savingField: TripProfileFieldName | null;
  editField: TripProfileFieldName | null;
  error: string | null;
  loadError: string | null;
  notFound: boolean;
  aiNotice: ApiAINotice | null;
  activeProposal: ItineraryEditProposal | null;
  suggestedReplies: string[];
  updatedAt: string | null;
}

const noopSubscribe = () => () => {};

function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const mounted = useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false
  );

  const isDark = resolvedTheme === 'dark';

  return (
    <button
      type="button"
      aria-label="Toggle theme"
      onClick={() => setTheme(isDark ? 'light' : 'dark')}
      className="icon-button"
      disabled={!mounted}
    >
      {!mounted ? (
        <span className="inline-block size-4.5" />
      ) : isDark ? (
        <Sun size={18} />
      ) : (
        <Moon size={18} />
      )}
    </button>
  );
}

function makeMessage(
  role: ChatMessage['role'],
  content: string,
  id = crypto.randomUUID()
): ChatMessage {
  return {
    id,
    role,
    content,
    createdAt: new Date(),
  };
}

function stateFromTripState(
  data: ApiTripState,
  guestSessionId: string | null,
  ownerKey: string | null,
  isAuthenticated: boolean
): WorkspaceState {
  return {
    tripId: data.trip.id,
    ownerKey,
    guestSessionId,
    isAuthenticated,
    displayName: data.trip.display_name?.trim() || 'Untitled draft trip',
    lifecycleStatus: data.trip.lifecycle_status ?? 'active',
    messages: apiMessagesToChatMessages(data.messages),
    profile: apiRequirementsToProfile(data.trip.requirements, data.trip.status),
    collectionStatus: apiStatusToCollectionStatus(data.trip.status),
    currentQuestion: apiNextQuestionToQuestion(data.next_question),
    isLoading: false,
    isSending: false,
    savingField: null,
    editField: null,
    error: null,
    loadError: null,
    notFound: false,
    aiNotice: data.ai_notice ?? null,
    activeProposal: data.active_proposal
      ? mapItineraryProposalResponse(data.active_proposal)
      : null,
    suggestedReplies: data.suggested_replies ?? [],
    updatedAt: data.trip.updated_at,
  };
}

function initialWorkspaceState(tripId: string): WorkspaceState {
  return {
    tripId,
    ownerKey: null,
    guestSessionId: null,
    isAuthenticated: false,
    displayName: 'Untitled draft trip',
    lifecycleStatus: 'active',
    messages: [],
    profile: emptyProfile(),
    collectionStatus: 'collecting',
    currentQuestion: null,
    isLoading: true,
    isSending: false,
    savingField: null,
    editField: null,
    error: null,
    loadError: null,
    notFound: false,
    aiNotice: null,
    activeProposal: null,
    suggestedReplies: [],
    updatedAt: null,
  };
}

function failureMessage(error: unknown): string {
  return userFacingApiError(error);
}

export function shouldFallbackToNonStreaming(
  error: unknown,
  receivedStreamChunk: boolean
): boolean {
  if (receivedStreamChunk) {
    return false;
  }
  if (error instanceof DOMException && error.name === 'AbortError') {
    return false;
  }
  if (error instanceof TripApiError) {
    if (
      error.status === 0 &&
      error.message === 'ReadableStream not supported'
    ) {
      return true;
    }
    if (error.code) {
      return false;
    }
    if (
      error.status === 400 ||
      error.status === 401 ||
      error.status === 403 ||
      error.status === 404 ||
      error.status === 409 ||
      error.status === 422 ||
      error.status === 429 ||
      error.status >= 500
    ) {
      return false;
    }
    return false;
  }
  return error instanceof TypeError;
}

export interface TripWorkspaceProps {
  tripId: string;
  activeView: WorkspaceView;
}

export function TripWorkspace({ tripId, activeView }: TripWorkspaceProps) {
  const router = useRouter();
  const { data: sessionData, isPending: isSessionPending } =
    authClient.useSession();
  const sessionUser = sessionData?.user ?? null;
  const isAuthenticated = Boolean(sessionUser);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [contextPanelOpen, setContextPanelOpen] = useState(false);
  const [shareDialogOpen, setShareDialogOpen] = useState(false);
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const exportingPdfRef = useRef(false);
  const [inputValue, setInputValue] = useState('');
  const [state, setState] = useState<WorkspaceState>(() =>
    initialWorkspaceState(tripId)
  );
  const stateRef = useRef(state);
  const activeTripIdRef = useRef(tripId);
  const requestEpochRef = useRef(0);
  const [research, setResearch] = useState<ResearchState>(EMPTY_RESEARCH);
  const researchRef = useRef<ResearchState>(EMPTY_RESEARCH);
  const [researchError, setResearchError] = useState<string | null>(null);
  const researchStartRef = useRef(false);
  const researchAutoStartRef = useRef<string | null>(null);
  const [streamingContent, setStreamingContent] = useState<string | null>(null);
  const [retryableTripId, setRetryableTripId] = useState<string | null>(null);
  const lastFailedMessageRef = useRef<{
    tripId: string;
    content: string;
    clientMessageId: string;
  } | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const workspaceAbortRef = useRef<AbortController | null>(null);
  const [itineraryVersionKey, setItineraryVersionKey] = useState(0);
  const [proposalBusy, setProposalBusy] = useState<
    'approve' | 'reject' | 'revise' | null
  >(null);
  const [sidebarTrips, setSidebarTrips] = useState<TripSummary[]>([]);
  const [creatingTrip, setCreatingTrip] = useState(false);
  const [retryingCategory, setRetryingCategory] = useState<string | null>(null);
  const [updatingAttractionId, setUpdatingAttractionId] = useState<
    string | null
  >(null);
  const [selectingOptionId, setSelectingOptionId] = useState<string | null>(
    null
  );

  const isCurrentTripAndEpoch = useCallback(
    (targetTripId: string, epoch: number) =>
      activeTripIdRef.current === targetTripId &&
      requestEpochRef.current === epoch,
    []
  );

  const commit = useCallback((next: WorkspaceState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  const applyResearch = useCallback(
    (next: ResearchState, targetTripId: string) => {
      if (activeTripIdRef.current !== targetTripId) {
        return;
      }
      researchRef.current = next;
      setResearch(next);
      observeResearchState(targetTripId, next);
      const ownerKey = stateRef.current.ownerKey;
      if (ownerKey) {
        setCachedTripWorkspace(ownerKey, targetTripId, { research: next });
      }
    },
    []
  );

  const refreshSidebarTrips = useCallback(
    async (
      guestSessionId: string | null,
      ownerKey: string | null,
      signal?: AbortSignal
    ) => {
      try {
        const res = await listTrips(guestSessionId, { limit: 30, signal });
        const mapped = mapTripListResponse(res);
        if (ownerKey) {
          setCachedTripList(ownerKey, mapped);
        }
        setSidebarTrips(mapped.trips);
      } catch {
        // Non-fatal sidebar list refresh.
      }
    },
    []
  );

  const beginResearch = useCallback(
    async (targetTripId: string, guestSessionId: string | null) => {
      if (
        researchStartRef.current ||
        activeTripIdRef.current !== targetTripId
      ) {
        return;
      }
      researchStartRef.current = true;
      setResearchError(null);
      try {
        const mappedJob = mapResearchJob(
          await startResearch(targetTripId, guestSessionId)
        );
        if (activeTripIdRef.current !== targetTripId) {
          return;
        }
        notifyResearchStarted(mappedJob);
        applyResearch(
          {
            ...researchRef.current,
            job: mappedJob,
            result: researchRef.current.result,
          },
          targetTripId
        );
      } catch (error) {
        if (activeTripIdRef.current !== targetTripId) {
          return;
        }
        notifyResearchStartFailed(error, {
          isRefresh: Boolean(researchRef.current.result),
        });
        setResearchError(failureMessage(error));
      } finally {
        researchStartRef.current = false;
      }
    },
    [applyResearch]
  );

  const syncResearch = useCallback(
    async (
      targetTripId: string,
      guestSessionId: string | null,
      tripStatus: ApiTripStatus,
      signal?: AbortSignal
    ) => {
      try {
        const latest = await getLatestResearch(
          targetTripId,
          guestSessionId,
          signal
        );
        if (activeTripIdRef.current !== targetTripId) {
          return;
        }
        const mapped = mapResearchResponse(latest);
        applyResearch(
          {
            ...mapped,
            result: mapped.result ?? researchRef.current.result,
          },
          targetTripId
        );
        if (mapped.job || tripStatus !== 'ready_for_research') {
          if (mapped.job) {
            researchAutoStartRef.current = targetTripId;
          }
          return;
        }
        if (researchAutoStartRef.current === targetTripId) {
          return;
        }
        researchAutoStartRef.current = targetTripId;
        await beginResearch(targetTripId, guestSessionId);
      } catch {
        // Ignored on abort or transient sync failures.
      }
    },
    [applyResearch, beginResearch]
  );

  const sendPromptForTrip = useCallback(
    async (
      targetTripId: string,
      guestSessionId: string | null,
      ownerKey: string | null,
      resolvedAuthenticated: boolean,
      content: string,
      epoch: number,
      overrideClientMessageId?: string
    ) => {
      const trimmed = content.trim();
      if (!trimmed) {
        return;
      }
      const clientMessageId = overrideClientMessageId ?? crypto.randomUUID();
      const optimisticId = `local-${clientMessageId}`;
      const optimisticMessage = makeMessage('user', trimmed, optimisticId);
      const base = stateRef.current;
      commit({
        ...base,
        messages: [...base.messages, optimisticMessage],
        isLoading: false,
        isSending: true,
        error: null,
        aiNotice: null,
      });
      setRetryableTripId(null);
      lastFailedMessageRef.current = null;
      setStreamingContent('');

      const rollbackOptimistic = (errorText: string | null) => {
        const current = stateRef.current;
        commit({
          ...current,
          messages: current.messages.filter((m) => m.id !== optimisticId),
          isSending: false,
          error: errorText,
        });
      };

      const controller = new AbortController();
      abortControllerRef.current = controller;
      let receivedStreamChunk = false;

      try {
        let streamText = '';
        const data = await sendTripMessageStream(
          targetTripId,
          guestSessionId,
          trimmed,
          clientMessageId,
          {
            signal: controller.signal,
            onStart: () => {
              if (!isCurrentTripAndEpoch(targetTripId, epoch)) return;
              receivedStreamChunk = true;
            },
            onDelta: (delta) => {
              if (!isCurrentTripAndEpoch(targetTripId, epoch)) return;
              receivedStreamChunk = true;
              streamText += delta;
              setStreamingContent(streamText);
            },
          }
        );
        if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
          return;
        }
        abortControllerRef.current = null;
        setStreamingContent(null);
        lastFailedMessageRef.current = null;
        setRetryableTripId(null);
        const nextState = stateFromTripState(
          data,
          guestSessionId,
          ownerKey,
          resolvedAuthenticated
        );
        commit(nextState);
        if (ownerKey) {
          setCachedTripWorkspace(ownerKey, targetTripId, {
            tripState: data,
          });
          invalidateTripListCache(ownerKey);
        }
        void refreshSidebarTrips(guestSessionId, ownerKey);
        void syncResearch(targetTripId, guestSessionId, data.trip.status);
      } catch (streamError) {
        if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
          return;
        }
        if (controller.signal.aborted) {
          abortControllerRef.current = null;
          setStreamingContent(null);
          if (receivedStreamChunk) {
            commit({ ...stateRef.current, isSending: false });
          } else {
            rollbackOptimistic(null);
          }
          return;
        }

        if (!shouldFallbackToNonStreaming(streamError, receivedStreamChunk)) {
          abortControllerRef.current = null;
          setStreamingContent(null);
          lastFailedMessageRef.current = {
            tripId: targetTripId,
            content: trimmed,
            clientMessageId,
          };
          setRetryableTripId(targetTripId);
          rollbackOptimistic(failureMessage(streamError));
          return;
        }

        try {
          const fallbackData = await sendTripMessage(
            targetTripId,
            guestSessionId,
            trimmed,
            clientMessageId
          );
          if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
            return;
          }
          abortControllerRef.current = null;
          setStreamingContent(null);
          lastFailedMessageRef.current = null;
          setRetryableTripId(null);
          const nextState = stateFromTripState(
            fallbackData,
            guestSessionId,
            ownerKey,
            resolvedAuthenticated
          );
          commit(nextState);
          if (ownerKey) {
            setCachedTripWorkspace(ownerKey, targetTripId, {
              tripState: fallbackData,
            });
            invalidateTripListCache(ownerKey);
          }
          void refreshSidebarTrips(guestSessionId, ownerKey);
          void syncResearch(
            targetTripId,
            guestSessionId,
            fallbackData.trip.status
          );
        } catch (fallbackError) {
          if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
            return;
          }
          abortControllerRef.current = null;
          setStreamingContent(null);
          lastFailedMessageRef.current = {
            tripId: targetTripId,
            content: trimmed,
            clientMessageId,
          };
          setRetryableTripId(targetTripId);
          rollbackOptimistic(failureMessage(fallbackError));
        }
      }
    },
    [commit, isCurrentTripAndEpoch, refreshSidebarTrips, syncResearch]
  );

  const loadTripWorkspace = useCallback(
    async (
      targetTripId: string,
      epoch: number,
      resolvedUserId: string | null
    ) => {
      await Promise.resolve();
      if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
        return;
      }
      const resolvedAuth = Boolean(resolvedUserId);
      let guestSessionId = resolvedAuth ? null : getStoredGuestSessionId();
      if (!resolvedAuth && !guestSessionId) {
        const status = await getGuestSessionStatus();
        if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
          return;
        }
        guestSessionId = status.active ? status.guest_session_id : null;
      }
      if (!resolvedAuth && !guestSessionId) {
        const nextPath =
          typeof window !== 'undefined'
            ? `${window.location.pathname}${window.location.search}`
            : workspaceHref(activeView, targetTripId);
        router.replace(`/login?next=${encodeURIComponent(nextPath)}`);
        return;
      }

      const ownerKey = buildCacheOwnerKey({
        userId: resolvedUserId,
        guestSessionId,
      });

      storeTripId(targetTripId);
      const pendingKey = `${PENDING_PROMPT_STORAGE_PREFIX}${targetTripId}`;
      const pendingPrompt =
        typeof sessionStorage !== 'undefined'
          ? sessionStorage.getItem(pendingKey)
          : null;
      if (pendingPrompt && typeof sessionStorage !== 'undefined') {
        sessionStorage.removeItem(pendingKey);
      }

      const cached = ownerKey
        ? getCachedTripWorkspace(ownerKey, targetTripId)
        : null;
      if (cached) {
        commit(
          stateFromTripState(
            cached.tripState,
            guestSessionId,
            ownerKey || null,
            resolvedAuth
          )
        );
        if (cached.research) {
          researchRef.current = cached.research;
          setResearch(cached.research);
          observeResearchState(targetTripId, cached.research);
        } else {
          researchRef.current = EMPTY_RESEARCH;
          setResearch(EMPTY_RESEARCH);
        }
      } else {
        researchRef.current = EMPTY_RESEARCH;
        setResearch(EMPTY_RESEARCH);
        commit({
          ...initialWorkspaceState(targetTripId),
          ownerKey: ownerKey || null,
          guestSessionId,
          isAuthenticated: resolvedAuth,
        });
      }

      const controller = new AbortController();
      workspaceAbortRef.current = controller;

      void refreshSidebarTrips(
        guestSessionId,
        ownerKey || null,
        controller.signal
      );

      if (pendingPrompt) {
        if (!isCurrentTripAndEpoch(targetTripId, epoch)) return;
        await sendPromptForTrip(
          targetTripId,
          guestSessionId,
          ownerKey || null,
          resolvedAuth,
          pendingPrompt,
          epoch
        );
        return;
      }

      try {
        const data = await getTrip(
          targetTripId,
          guestSessionId,
          0,
          controller.signal
        );
        if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
          return;
        }
        const nextState = stateFromTripState(
          data,
          guestSessionId,
          ownerKey || null,
          resolvedAuth
        );
        commit(nextState);
        if (ownerKey) {
          setCachedTripWorkspace(ownerKey, targetTripId, {
            tripState: data,
          });
        }
        void syncResearch(
          data.trip.id,
          guestSessionId,
          data.trip.status,
          controller.signal
        );
      } catch (error) {
        if (!isCurrentTripAndEpoch(targetTripId, epoch)) {
          return;
        }
        if (error instanceof TripApiError && error.code === 'aborted') {
          return;
        }
        if (
          error instanceof TripApiError &&
          (error.status === 404 || error.status === 403 || error.status === 422)
        ) {
          clearStoredTripId();
          commit({
            ...initialWorkspaceState(targetTripId),
            ownerKey: ownerKey || null,
            guestSessionId,
            isAuthenticated: resolvedAuth,
            isLoading: false,
            notFound: true,
            loadError:
              'This trip could not be found or is no longer available in your account.',
          });
          return;
        }
        commit({
          ...stateRef.current,
          ownerKey: ownerKey || null,
          guestSessionId,
          isAuthenticated: resolvedAuth,
          isLoading: false,
          loadError: failureMessage(error),
        });
      }
    },
    [
      activeView,
      commit,
      isCurrentTripAndEpoch,
      refreshSidebarTrips,
      router,
      sendPromptForTrip,
      syncResearch,
    ]
  );

  const sessionUserId = sessionUser?.id ?? null;

  useEffect(() => {
    if (isSessionPending) {
      return;
    }
    activeTripIdRef.current = tripId;
    requestEpochRef.current += 1;
    const epoch = requestEpochRef.current;
    researchAutoStartRef.current = null;
    lastFailedMessageRef.current = null;

    void loadTripWorkspace(tripId, epoch, sessionUserId);

    return () => {
      workspaceAbortRef.current?.abort();
      abortControllerRef.current?.abort();
    };
  }, [isSessionPending, loadTripWorkspace, sessionUserId, tripId]);

  const selectView = useCallback(
    (next: WorkspaceView) => {
      setSidebarOpen(false);
      router.push(workspaceHref(next, tripId));
    },
    [router, tripId]
  );

  const handleSelectTrip = useCallback(
    (nextTripId: string) => {
      setSidebarOpen(false);
      if (nextTripId === tripId) return;
      router.push(workspaceHref(activeView, nextTripId));
    },
    [activeView, router, tripId]
  );

  const handleCreateTrip = useCallback(async () => {
    if (creatingTrip || isSessionPending) return;
    setCreatingTrip(true);
    try {
      const existingSession = isAuthenticated
        ? null
        : getStoredGuestSessionId();
      const created = await createTrip(existingSession);
      const nextGuestSessionId = created.trip.guest_session_id;
      if (!isAuthenticated && nextGuestSessionId) {
        storeGuestSessionId(nextGuestSessionId);
      }
      const nextOwnerKey = buildCacheOwnerKey({
        userId: sessionUserId,
        guestSessionId: nextGuestSessionId,
      });
      if (nextOwnerKey) {
        setCachedTripWorkspace(nextOwnerKey, created.trip.id, {
          tripState: {
            trip: created.trip,
            messages: created.messages,
            next_question: created.next_question,
            ai_notice: null,
            active_proposal: null,
          },
        });
        invalidateTripListCache(nextOwnerKey);
      }
      setSidebarOpen(false);
      router.push(workspaceHref('overview', created.trip.id));
    } catch {
      setCreatingTrip(false);
    }
  }, [creatingTrip, isAuthenticated, isSessionPending, router, sessionUserId]);

  const handleSignOut = useCallback(async () => {
    abortControllerRef.current?.abort();
    workspaceAbortRef.current?.abort();
    if (isAuthenticated) {
      await authClient.signOut().catch(() => null);
    } else {
      await clearServerGuestSession();
    }
    clearAuthTokenCache();
    clearAllTripCaches();
    clearOperationNotificationsForSession();
    clearStoredTripId();
    notifySignedOut();
    router.replace('/login');
  }, [isAuthenticated, router]);

  const handleRetryLoad = useCallback(() => {
    requestEpochRef.current += 1;
    void loadTripWorkspace(tripId, requestEpochRef.current, sessionUserId);
  }, [loadTripWorkspace, sessionUserId, tripId]);

  const handleExportPdf = useCallback(async () => {
    if (!tripId || exportingPdfRef.current) return;
    const current = stateRef.current;
    if (!current.isAuthenticated && !current.guestSessionId) return;
    exportingPdfRef.current = true;
    setIsExportingPdf(true);
    try {
      const { blob, filename } = await downloadTripPdf(tripId, {
        guestSessionId: current.guestSessionId,
      });
      triggerBrowserFileDownload(blob, filename);
      notify.success({
        title: 'PDF downloaded',
        description: filename,
      });
    } catch (err) {
      notify.error({
        title: 'PDF export failed',
        description: userFacingApiError(err),
      });
    } finally {
      exportingPdfRef.current = false;
      setIsExportingPdf(false);
    }
  }, [tripId]);

  const handleStopStreaming = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setStreamingContent(null);
    commit({ ...stateRef.current, isSending: false });
  }, [commit]);

  const handleSend = useCallback(
    async (content: string) => {
      const current = stateRef.current;
      const hasIdentity =
        current.isAuthenticated || Boolean(current.guestSessionId);
      if (
        !content.trim() ||
        current.isSending ||
        !hasIdentity ||
        current.notFound
      ) {
        return;
      }
      lastFailedMessageRef.current = null;
      setRetryableTripId(null);
      await sendPromptForTrip(
        tripId,
        current.guestSessionId,
        current.ownerKey,
        current.isAuthenticated,
        content,
        requestEpochRef.current
      );
    },
    [sendPromptForTrip, tripId]
  );

  const handleRetryMessage = useCallback(async () => {
    const failed = lastFailedMessageRef.current;
    const current = stateRef.current;
    const hasIdentity =
      current.isAuthenticated || Boolean(current.guestSessionId);
    if (
      !failed ||
      failed.tripId !== tripId ||
      current.isSending ||
      !hasIdentity ||
      current.notFound
    ) {
      return;
    }
    await sendPromptForTrip(
      tripId,
      current.guestSessionId,
      current.ownerKey,
      current.isAuthenticated,
      failed.content,
      requestEpochRef.current,
      failed.clientMessageId
    );
  }, [sendPromptForTrip, tripId]);

  const handleQuickReply = useCallback(
    (value: string) => {
      if (stateRef.current.isSending || !value.trim()) {
        return;
      }
      setInputValue('');
      void handleSend(value);
    },
    [handleSend]
  );

  const handleUpdateField = useCallback(
    async (name: TripProfileFieldName, value: unknown) => {
      const current = stateRef.current;
      const epoch = requestEpochRef.current;
      const hasIdentity =
        current.isAuthenticated || Boolean(current.guestSessionId);
      if (!hasIdentity || current.isSending || current.savingField) {
        return;
      }

      const update = profileUpdateToPatch(name, value);
      if (update.error || !update.patch) {
        commit({
          ...current,
          editField: null,
          error: update.error ?? 'That value could not be saved.',
        });
        return;
      }

      const rollbackProfile = current.profile;
      const patch = update.patch;
      const guestSessionId = current.guestSessionId;
      const ownerKey = current.ownerKey;
      commit({
        ...current,
        profile: applyOptimisticField(current.profile, name, value),
        editField: null,
        savingField: name,
        error: null,
      });

      try {
        const data = await patchTripRequirements(tripId, guestSessionId, patch);
        if (!isCurrentTripAndEpoch(tripId, epoch)) return;
        commit(
          stateFromTripState(
            data,
            guestSessionId,
            ownerKey,
            current.isAuthenticated
          )
        );
        if (ownerKey) {
          setCachedTripWorkspace(ownerKey, tripId, { tripState: data });
          invalidateTripListCache(ownerKey);
        }
        void refreshSidebarTrips(guestSessionId, ownerKey);
        void syncResearch(data.trip.id, guestSessionId, data.trip.status);
      } catch (error) {
        if (!isCurrentTripAndEpoch(tripId, epoch)) return;
        commit({
          ...stateRef.current,
          profile: rollbackProfile,
          savingField: null,
          error: failureMessage(error),
        });
      }
    },
    [commit, isCurrentTripAndEpoch, refreshSidebarTrips, syncResearch, tripId]
  );

  const handleRetryResearch = useCallback(() => {
    const current = stateRef.current;
    if (!current.isAuthenticated && !current.guestSessionId) return;
    setResearchError(null);
    void beginResearch(tripId, current.guestSessionId);
  }, [beginResearch, tripId]);

  const handleRefreshResearch = useCallback(async () => {
    const current = stateRef.current;
    if (!current.isAuthenticated && !current.guestSessionId) return;
    setResearchError(null);
    try {
      const mappedJob = mapResearchJob(
        await refreshResearch(tripId, current.guestSessionId)
      );
      if (activeTripIdRef.current !== tripId) return;
      notifyResearchStarted(mappedJob);
      applyResearch(
        {
          ...researchRef.current,
          job: mappedJob,
          result: researchRef.current.result,
        },
        tripId
      );
    } catch (error) {
      if (activeTripIdRef.current !== tripId) return;
      notifyResearchStartFailed(error, { isRefresh: true });
      setResearchError(failureMessage(error));
    }
  }, [applyResearch, tripId]);

  const handleRetryCategory = useCallback(
    async (category: string) => {
      const current = stateRef.current;
      if (!current.isAuthenticated && !current.guestSessionId) return;
      setResearchError(null);
      setRetryingCategory(category);
      try {
        const mappedJob = mapResearchJob(
          await retryResearchCategory(tripId, current.guestSessionId, category)
        );
        if (activeTripIdRef.current !== tripId) return;
        notifyResearchStarted(mappedJob);
        applyResearch(
          {
            ...researchRef.current,
            job: mappedJob,
            result: researchRef.current.result,
          },
          tripId
        );
      } catch (error) {
        if (activeTripIdRef.current !== tripId) return;
        notifyResearchStartFailed(error, { category });
        setResearchError(failureMessage(error));
      } finally {
        if (activeTripIdRef.current === tripId) {
          setRetryingCategory(null);
        }
      }
    },
    [applyResearch, tripId]
  );

  const handleUpdateAttractionSelection = useCallback(
    async (payload: {
      attraction_id: string;
      name: string;
      category?: string | null;
      state: AttractionUserState;
    }) => {
      const current = stateRef.current;
      if (!current.isAuthenticated && !current.guestSessionId) return;
      setUpdatingAttractionId(payload.attraction_id);
      try {
        const updated = await updateAttractionSelection(
          tripId,
          current.guestSessionId,
          payload
        );
        if (activeTripIdRef.current !== tripId) return;
        const mapped = mapResearchResponse(updated);
        applyResearch(
          {
            ...mapped,
            result: mapped.result ?? researchRef.current.result,
          },
          tripId
        );
      } catch (error) {
        if (activeTripIdRef.current !== tripId) return;
        setResearchError(failureMessage(error));
      } finally {
        if (activeTripIdRef.current === tripId) {
          setUpdatingAttractionId(null);
        }
      }
    },
    [applyResearch, tripId]
  );

  const handleApproveProposal = useCallback(
    async (
      proposalId: string,
      conflictResolutions?: Record<string, ConflictResolutionDecision>,
      idempotencyKey?: string
    ) => {
      const current = stateRef.current;
      if (!current.isAuthenticated && !current.guestSessionId) return;
      setProposalBusy('approve');
      try {
        const res = await approveItineraryProposal(
          tripId,
          proposalId,
          current.guestSessionId,
          current.activeProposal?.baseVersionNumber ?? null,
          conflictResolutions,
          idempotencyKey ?? `approve-${proposalId}`
        );
        if (activeTripIdRef.current !== tripId) return;
        const latest = stateRef.current;
        const msgText =
          res.checkpoint_created === false
            ? 'Proposal approved with no net changes; the current itinerary stays unchanged.'
            : `Applied approved itinerary changes as Draft v${res.itinerary.version_number}. Open Itinerary or Budget to review.`;
        commit({
          ...latest,
          activeProposal: null,
          messages: [...latest.messages, makeMessage('assistant', msgText)],
          error: null,
        });
        notifyProposalApproved(
          proposalId,
          res.itinerary.version_number,
          res.checkpoint_created ?? true
        );
        setItineraryVersionKey((k) => k + 1);
      } catch (err) {
        if (activeTripIdRef.current !== tripId) return;
        notifyProposalApproveFailed(err);
        commit({
          ...stateRef.current,
          error: failureMessage(err),
        });
      } finally {
        if (activeTripIdRef.current === tripId) {
          setProposalBusy(null);
        }
      }
    },
    [commit, tripId]
  );

  const handleRejectProposal = useCallback(
    async (proposalId: string) => {
      const current = stateRef.current;
      if (!current.isAuthenticated && !current.guestSessionId) return;
      setProposalBusy('reject');
      try {
        await rejectItineraryProposal(
          tripId,
          proposalId,
          current.guestSessionId
        );
        if (activeTripIdRef.current !== tripId) return;
        const latest = stateRef.current;
        commit({
          ...latest,
          activeProposal: null,
          messages: [
            ...latest.messages,
            makeMessage(
              'assistant',
              'Rejected the proposed itinerary changes. Your active itinerary remains unchanged.'
            ),
          ],
          error: null,
        });
      } catch (err) {
        if (activeTripIdRef.current !== tripId) return;
        commit({
          ...stateRef.current,
          error: failureMessage(err),
        });
      } finally {
        if (activeTripIdRef.current === tripId) {
          setProposalBusy(null);
        }
      }
    },
    [commit, tripId]
  );

  const handleReviseProposal = useCallback(
    async (proposalId: string, feedback: string) => {
      const current = stateRef.current;
      if (!current.isAuthenticated && !current.guestSessionId) return;
      setProposalBusy('revise');
      try {
        const revised = await reviseItineraryProposal(
          tripId,
          proposalId,
          current.guestSessionId,
          feedback
        );
        if (activeTripIdRef.current !== tripId) return;
        const mapped = mapItineraryProposalResponse(revised);
        commit({
          ...stateRef.current,
          activeProposal: mapped,
          error: null,
        });
      } catch (err) {
        if (activeTripIdRef.current !== tripId) return;
        commit({
          ...stateRef.current,
          error: failureMessage(err),
        });
      } finally {
        if (activeTripIdRef.current === tripId) {
          setProposalBusy(null);
        }
      }
    },
    [commit, tripId]
  );

  const handleProposalCreated = useCallback(
    (proposal: ItineraryEditProposal) => {
      commit({
        ...stateRef.current,
        activeProposal: proposal,
      });
    },
    [commit]
  );

  const handleSelectBookingOption = useCallback(
    async (selection: { hotelId?: string; routeId?: string }) => {
      const current = stateRef.current;
      if (!current.isAuthenticated && !current.guestSessionId) return;
      const targetId = selection.hotelId ?? selection.routeId ?? null;
      setSelectingOptionId(targetId);
      try {
        const updated = await selectResearchBookingOption(
          tripId,
          current.guestSessionId,
          {
            hotel_id: selection.hotelId ?? null,
            route_id: selection.routeId ?? null,
          }
        );
        if (activeTripIdRef.current !== tripId) return;
        const mapped = mapResearchResponse(updated);
        applyResearch(
          {
            ...mapped,
            result: mapped.result ?? researchRef.current.result,
          },
          tripId
        );
      } catch (error) {
        if (activeTripIdRef.current !== tripId) return;
        setResearchError(failureMessage(error));
      } finally {
        if (activeTripIdRef.current === tripId) {
          setSelectingOptionId(null);
        }
      }
    },
    [applyResearch, tripId]
  );

  const researchStatus = research.job?.status ?? null;
  const researchJobId = research.job?.id ?? null;
  const anyActiveResearchJob =
    isResearchActive(researchStatus) ||
    (research.activeJobs ?? []).some((j) => isResearchActive(j.status));
  const hasCategoryFreshness = Boolean(
    research.result?.categoryStatuses?.some((c) => c.category === 'insights')
  );
  const backendOutdated =
    Object.keys(research.outdatedCategories ?? {}).length > 0;
  const researchOutdated = hasCategoryFreshness
    ? backendOutdated
    : isResearchOutdated(state.updatedAt, research.job?.createdAt ?? null);
  const guestSessionId = state.guestSessionId;
  const workspaceOwnerKey = state.ownerKey;
  const workspaceAuthenticated = state.isAuthenticated;
  const hasWorkspaceIdentity =
    workspaceAuthenticated || Boolean(guestSessionId);

  useEffect(() => {
    if (!tripId || !hasWorkspaceIdentity || !anyActiveResearchJob) {
      return;
    }

    let cancelled = false;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const latest = await getLatestResearch(
          tripId,
          guestSessionId,
          controller.signal
        );
        if (cancelled || activeTripIdRef.current !== tripId) {
          return;
        }
        const mapped = mapResearchResponse(latest);
        applyResearch(
          {
            ...mapped,
            result: mapped.result ?? researchRef.current.result,
          },
          tripId
        );
        if (
          mapped.job?.status === 'completed' ||
          mapped.job?.status === 'failed'
        ) {
          const refreshed = await getTrip(
            tripId,
            guestSessionId,
            1,
            controller.signal
          );
          if (!cancelled && activeTripIdRef.current === tripId) {
            commit(
              stateFromTripState(
                refreshed,
                guestSessionId,
                workspaceOwnerKey,
                workspaceAuthenticated
              )
            );
            if (workspaceOwnerKey) {
              setCachedTripWorkspace(workspaceOwnerKey, tripId, {
                tripState: refreshed,
              });
            }
          }
        }
      } catch {
        // Ignored on abort or transient polling failure.
      }
    };

    void poll();
    const timer = setInterval(() => {
      void poll();
    }, RESEARCH_POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, [
    tripId,
    guestSessionId,
    workspaceOwnerKey,
    workspaceAuthenticated,
    hasWorkspaceIdentity,
    anyActiveResearchJob,
    researchStatus,
    researchJobId,
    applyResearch,
    commit,
  ]);

  const {
    messages,
    profile,
    collectionStatus,
    currentQuestion,
    editField,
    isLoading,
    isSending,
    error,
    loadError,
    notFound,
  } = state;

  return (
    <div className="bg-background flex h-dvh flex-col overflow-hidden">
      <div className="relative min-h-0 min-w-0 flex-1 overflow-hidden">
        {sidebarOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 lg:hidden"
            onClick={() => setSidebarOpen(false)}
          />
        )}
        {contextPanelOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 lg:hidden"
            onClick={() => setContextPanelOpen(false)}
          />
        )}
        <nav
          className={cn(
            'border-border bg-sidebar fixed inset-y-0 left-0 z-30 flex transform flex-col border-r transition-all duration-300 ease-in-out',
            'w-72',
            sidebarCollapsed ? 'lg:w-20' : 'lg:w-72',
            '-translate-x-full lg:translate-x-0',
            sidebarOpen && 'translate-x-0'
          )}
        >
          <TripSidebar
            collapsed={sidebarCollapsed}
            setCollapsed={setSidebarCollapsed}
            activeView={activeView}
            onSelectView={selectView}
            currentTripId={tripId}
            currentTripName={state.displayName}
            currentTripLifecycle={state.lifecycleStatus}
            trips={sidebarTrips}
            onSelectTrip={handleSelectTrip}
            onCreateTrip={handleCreateTrip}
            creatingTrip={creatingTrip}
            onSignOut={() => void handleSignOut()}
            isAuthenticated={isAuthenticated}
            user={
              sessionUser
                ? { name: sessionUser.name, email: sessionUser.email }
                : null
            }
          />
        </nav>

        <aside
          className={cn(
            'border-border bg-sidebar fixed inset-y-0 right-0 z-30 flex w-80 transform flex-col border-l transition-transform duration-300 ease-in-out',
            'translate-x-full',
            contextPanelOpen && 'translate-x-0'
          )}
        >
          <TripContextPanel
            key={`panel-${tripId}`}
            profile={profile}
            initialPrompt={
              messages.find((message) => message.role === 'user')?.content ??
              null
            }
            onClose={() => setContextPanelOpen(false)}
            onUpdate={handleUpdateField}
            editField={editField}
            setEditField={(name) =>
              commit({ ...stateRef.current, editField: name })
            }
          />
        </aside>

        <main
          className={cn(
            'flex h-full min-h-0 min-w-0 flex-col overflow-hidden transition-[margin] duration-300 ease-in-out',
            sidebarCollapsed ? 'lg:ml-20' : 'lg:ml-72',
            contextPanelOpen ? 'lg:mr-80' : 'lg:mr-0'
          )}
        >
          <header className="border-border bg-background/80 z-40 flex h-16 shrink-0 items-center justify-between border-b px-4 backdrop-blur-md">
            <div className="flex min-w-0 items-center gap-2">
              <button
                type="button"
                aria-label="Open navigation menu"
                onClick={() => setSidebarOpen(!sidebarOpen)}
                className="icon-button lg:hidden"
              >
                <Menu size={20} />
              </button>
              <span className="text-muted-foreground hidden truncate text-sm font-medium sm:inline">
                {state.displayName}
              </span>
            </div>

            <div className="ml-auto flex items-center gap-2">
              {!isLoading && !notFound && !loadError && (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={isExportingPdf}
                    onClick={() => void handleExportPdf()}
                    aria-label="Export trip PDF"
                    className="gap-1.5 rounded-full"
                  >
                    {isExportingPdf ? (
                      <>
                        <Spinner />
                        <span className="hidden sm:inline">Exporting...</span>
                      </>
                    ) : (
                      <>
                        <Download className="size-4" />
                        <span className="hidden sm:inline">Export PDF</span>
                      </>
                    )}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setShareDialogOpen(true)}
                    aria-label="Share trip"
                    className="gap-1.5 rounded-full"
                  >
                    <Share2 className="size-4" />
                    <span className="hidden sm:inline">Share</span>
                  </Button>
                </>
              )}
              <ThemeToggle />
              <button
                type="button"
                aria-label={
                  contextPanelOpen
                    ? 'Close trip overview'
                    : 'Open trip overview'
                }
                aria-expanded={contextPanelOpen}
                onClick={() => setContextPanelOpen((prev) => !prev)}
                className="border-border hover:bg-muted flex items-center rounded-full border p-2.5 text-xs font-medium transition-colors"
              >
                <Info className="mr-1 size-5 sm:size-4" />
                <span className="hidden sm:block">Trip details</span>
              </button>
            </div>
          </header>

          {notFound || loadError ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-4 p-6">
              {sessionUser?.id && (
                <div className="w-full max-w-md">
                  <GuestClaimPrompt
                    userId={sessionUser.id}
                    variant="banner"
                    onClaimCompleted={() => handleRetryLoad()}
                  />
                </div>
              )}
              <div className="border-border bg-card w-full max-w-md space-y-4 rounded-2xl border p-6 text-center shadow-sm">
                <h2 className="text-lg font-semibold">
                  {notFound ? 'Trip unavailable' : 'Could not load trip'}
                </h2>
                <p className="text-muted-foreground text-sm">{loadError}</p>
                <div className="flex flex-wrap justify-center gap-2">
                  <Link
                    href="/my-trips"
                    className="border-border hover:bg-muted inline-flex h-9 items-center justify-center rounded-xl border px-4 text-sm font-medium"
                  >
                    Back to My Trips
                  </Link>
                  {!notFound && (
                    <Button type="button" size="sm" onClick={handleRetryLoad}>
                      Retry
                    </Button>
                  )}
                  <Button
                    type="button"
                    size="sm"
                    onClick={handleCreateTrip}
                    disabled={creatingTrip}
                  >
                    {creatingTrip ? 'Creating...' : 'Start new trip'}
                  </Button>
                </div>
              </div>
            </div>
          ) : isLoading ? (
            <div className="flex-1 space-y-4 p-6">
              <Skeleton className="h-8 w-56 rounded-xl" />
              <Skeleton className="h-28 w-full rounded-2xl" />
              <Skeleton className="h-28 w-3/4 rounded-2xl" />
            </div>
          ) : activeView === 'overview' ? (
            <AssistantChat
              key={`chat-${tripId}`}
              messages={messages}
              isSending={isSending}
              streamingContent={streamingContent}
              onStopStreaming={handleStopStreaming}
              inputValue={inputValue}
              onInputChange={setInputValue}
              onSend={handleSend}
              currentQuestion={currentQuestion}
              onQuickReply={handleQuickReply}
              backendSuggestions={state.suggestedReplies}
              collectionStatus={collectionStatus}
              profile={profile}
              error={error}
              onRetry={
                error && retryableTripId === tripId
                  ? handleRetryMessage
                  : undefined
              }
              aiNotice={state.aiNotice}
              research={research}
              activeProposal={state.activeProposal}
              isApplyingProposal={proposalBusy === 'approve'}
              isRejectingProposal={proposalBusy === 'reject'}
              isRevisingProposal={proposalBusy === 'revise'}
              onApproveProposal={handleApproveProposal}
              onRejectProposal={handleRejectProposal}
              onReviseProposal={handleReviseProposal}
              onOpenItinerary={() => selectView('itinerary')}
            />
          ) : activeView === 'research' ? (
            <ResearchView
              key={`research-${tripId}`}
              research={research}
              researchOutdated={researchOutdated}
              researchError={researchError}
              loading={isLoading}
              onRetryResearch={handleRetryResearch}
              onRefreshResearch={handleRefreshResearch}
              onRetryCategory={handleRetryCategory}
              retryingCategory={retryingCategory}
              onExploreAttractions={() => selectView('attractions')}
              onSelectBookingOption={handleSelectBookingOption}
              selectingOptionId={selectingOptionId}
              onGoToChat={() => selectView('overview')}
            />
          ) : activeView === 'attractions' ? (
            <AttractionsView
              key={`attractions-${tripId}`}
              research={research}
              loading={isLoading}
              onRetryResearch={handleRetryResearch}
              onRetryCategory={handleRetryCategory}
              retryingCategory={retryingCategory}
              onUpdateAttractionSelection={handleUpdateAttractionSelection}
              updatingAttractionId={updatingAttractionId}
              onGoToResearch={() => selectView('research')}
              onGoToChat={() => selectView('overview')}
            />
          ) : activeView === 'budget' ? (
            <BudgetView
              key={`budget-${tripId}`}
              tripId={tripId}
              guestSessionId={guestSessionId}
              isAuthenticated={isAuthenticated}
              itineraryVersionKey={itineraryVersionKey}
              research={research}
              profile={profile}
              loading={isLoading}
              onRetryResearch={handleRetryResearch}
              onGoToChat={() => selectView('overview')}
            />
          ) : activeView === 'bookings' ? (
            <BookingView
              key={`bookings-${tripId}`}
              tripId={tripId}
              guestSessionId={guestSessionId}
              isAuthenticated={isAuthenticated}
              loading={isLoading}
              onGoToChat={() => selectView('overview')}
            />
          ) : (
            <ItineraryView
              key={`itinerary-${tripId}`}
              tripId={tripId}
              guestSessionId={guestSessionId}
              isAuthenticated={isAuthenticated}
              research={research}
              loading={isLoading}
              activeProposal={state.activeProposal}
              isApplyingProposal={proposalBusy === 'approve'}
              isRejectingProposal={proposalBusy === 'reject'}
              isRevisingProposal={proposalBusy === 'revise'}
              itineraryVersionKey={itineraryVersionKey}
              onProposalCreated={handleProposalCreated}
              onApproveProposal={handleApproveProposal}
              onRejectProposal={handleRejectProposal}
              onReviseProposal={handleReviseProposal}
              onItineraryChanged={() =>
                setItineraryVersionKey((prev) => prev + 1)
              }
              onGoToChat={() => selectView('overview')}
            />
          )}
        </main>
      </div>
      <TripShareDialog
        open={shareDialogOpen}
        onOpenChange={setShareDialogOpen}
        tripId={tripId}
        tripName={state.displayName}
        isAuthenticated={isAuthenticated}
      />
    </div>
  );
}
