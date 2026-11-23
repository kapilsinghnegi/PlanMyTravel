'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Info, Menu, Moon, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';

import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';
import { AssistantChat } from '@/features/trip-creation/components/assistant-chat';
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
  profileUpdateToPatch,
} from '@/features/trip-creation/services/trip-mapping';
import {
  isResearchActive,
  isResearchOutdated,
  mapResearchJob,
  mapResearchResponse,
} from '@/features/trip-creation/services/research-mapping';
import {
  clearStoredTripId,
  approveItineraryProposal,
  createTrip,
  getLatestResearch,
  getStoredGuestSessionId,
  getStoredTripId,
  getTrip,
  patchTripRequirements,
  rejectItineraryProposal,
  reviseItineraryProposal,
  selectResearchBookingOption,
  sendTripMessage,
  sendTripMessageStream,
  startResearch,
  storeGuestSessionId,
  storeTripId,
  TripApiError,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import { mapItineraryProposalResponse } from '@/features/trip-creation/services/itinerary-mapping';
import type { ItineraryEditProposal } from '@/features/trip-creation/types/itinerary';
import {
  emptyProfile,
  workspaceHref,
  workspaceViewFromSearch,
} from '@/features/trip-creation/types';
import type {
  ApiAINotice,
  ApiCreateTripResponse,
  ApiTripState,
  ApiTripStatus,
  ChatMessage,
  CollectionStatus,
  ResearchState,
  TripProfile,
  TripProfileFieldName,
  TripQuestion,
  WorkspaceView,
} from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

const INITIAL_PROMPT_STORAGE_KEY = 'planmytravel:initial-prompt';
const RESEARCH_POLL_INTERVAL_MS = 2500;

const EMPTY_RESEARCH: ResearchState = { job: null, result: null };

interface WorkspaceState {
  tripId: string | null;
  guestSessionId: string | null;
  messages: ChatMessage[];
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  isSending: boolean;
  savingField: TripProfileFieldName | null;
  editField: TripProfileFieldName | null;
  error: string | null;
  aiNotice: ApiAINotice | null;
  activeProposal: ItineraryEditProposal | null;
  updatedAt: string | null;
}

function ThemeToggle() {
  const { theme, setTheme } = useTheme();

  return (
    <button
      type="button"
      aria-label="Toggle theme"
      onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
      className="icon-button"
    >
      {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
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
  guestSessionId: string
): WorkspaceState {
  return {
    tripId: data.trip.id,
    guestSessionId,
    messages: apiMessagesToChatMessages(data.messages),
    profile: apiRequirementsToProfile(data.trip.requirements, data.trip.status),
    collectionStatus: apiStatusToCollectionStatus(data.trip.status),
    currentQuestion: apiNextQuestionToQuestion(data.next_question),
    isSending: false,
    savingField: null,
    editField: null,
    error: null,
    aiNotice: data.ai_notice ?? null,
    activeProposal: data.active_proposal
      ? mapItineraryProposalResponse(data.active_proposal)
      : null,
    updatedAt: data.trip.updated_at,
  };
}

function stateFromCreate(data: ApiCreateTripResponse): WorkspaceState {
  return stateFromTripState(
    {
      trip: data.trip,
      messages: data.messages,
      next_question: data.next_question,
      ai_notice: null,
      active_proposal: null,
    },
    data.trip.guest_session_id
  );
}

function initialState(): WorkspaceState {
  return {
    tripId: null,
    guestSessionId: null,
    messages: [],
    profile: emptyProfile(),
    collectionStatus: 'collecting',
    currentQuestion: null,
    isSending: true,
    savingField: null,
    editField: null,
    error: null,
    aiNotice: null,
    activeProposal: null,
    updatedAt: null,
  };
}

function failureMessage(error: unknown): string {
  return userFacingApiError(error);
}

export default function TripNewPage() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [contextPanelOpen, setContextPanelOpen] = useState(false);
  const [inputValue, setInputValue] = useState('');
  const [state, setState] = useState<WorkspaceState>(initialState);
  const stateRef = useRef(state);
  const initStartedRef = useRef(false);
  const [research, setResearch] = useState<ResearchState>(EMPTY_RESEARCH);
  const [researchError, setResearchError] = useState<string | null>(null);
  const [view, setView] = useState<WorkspaceView>('overview');
  const researchRef = useRef<ResearchState>(EMPTY_RESEARCH);
  const researchStartRef = useRef(false);
  const researchAutoStartRef = useRef<string | null>(null);
  const [streamingContent, setStreamingContent] = useState<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const [itineraryVersionKey, setItineraryVersionKey] = useState(0);
  const [proposalBusy, setProposalBusy] = useState<
    'approve' | 'reject' | 'revise' | null
  >(null);

  const {
    messages,
    profile,
    collectionStatus,
    currentQuestion,
    editField,
    isSending,
    error,
  } = state;

  const commit = useCallback((next: WorkspaceState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  const applyResearch = useCallback((next: ResearchState) => {
    researchRef.current = next;
    setResearch(next);
  }, []);

  const beginResearch = useCallback(
    async (tripId: string, guestSessionId: string) => {
      if (researchStartRef.current) {
        return;
      }
      researchStartRef.current = true;
      setResearchError(null);
      try {
        const job = await startResearch(tripId, guestSessionId);
        applyResearch({
          job: mapResearchJob(job),
          result: researchRef.current.result,
        });
      } catch (error) {
        setResearchError(failureMessage(error));
      } finally {
        researchStartRef.current = false;
      }
    },
    [applyResearch]
  );

  const syncResearch = useCallback(
    async (
      tripId: string,
      guestSessionId: string,
      tripStatus: ApiTripStatus
    ) => {
      if (tripStatus !== 'ready_for_research') {
        return;
      }
      try {
        const latest = await getLatestResearch(tripId, guestSessionId);
        const mapped = mapResearchResponse(latest);
        applyResearch({
          job: mapped.job,
          result: mapped.result ?? researchRef.current.result,
        });
        if (mapped.job) {
          researchAutoStartRef.current = tripId;
          return;
        }
        if (researchAutoStartRef.current === tripId) {
          return;
        }
        researchAutoStartRef.current = tripId;
        await beginResearch(tripId, guestSessionId);
      } catch {
        // A transient sync failure is retried the next time the trip state changes.
      }
    },
    [applyResearch, beginResearch]
  );

  const initialize = useCallback(async () => {
    const initialPrompt =
      typeof sessionStorage !== 'undefined'
        ? sessionStorage.getItem(INITIAL_PROMPT_STORAGE_KEY)
        : null;

    const storedGuestSessionId = getStoredGuestSessionId();
    const storedTripId = getStoredTripId();

    if (!initialPrompt && storedTripId && storedGuestSessionId) {
      try {
        const data = await getTrip(storedTripId, storedGuestSessionId);
        commit(stateFromTripState(data, storedGuestSessionId));
        void syncResearch(data.trip.id, storedGuestSessionId, data.trip.status);
        return;
      } catch (error) {
        if (
          error instanceof TripApiError &&
          (error.status === 404 || error.status === 410)
        ) {
          clearStoredTripId();
        } else {
          throw error;
        }
      }
    }

    const created = await createTrip(storedGuestSessionId);
    const guestSessionId = created.trip.guest_session_id;
    storeGuestSessionId(guestSessionId);
    storeTripId(created.trip.id);
    if (initialPrompt && typeof sessionStorage !== 'undefined') {
      sessionStorage.removeItem(INITIAL_PROMPT_STORAGE_KEY);
    }

    if (!initialPrompt) {
      commit(stateFromCreate(created));
      return;
    }

    const clientMessageId = crypto.randomUUID();
    const optimisticMessage = makeMessage(
      'user',
      initialPrompt,
      `local-${clientMessageId}`
    );
    commit({
      ...stateFromCreate(created),
      messages: [optimisticMessage],
      isSending: true,
    });

    try {
      const data = await sendTripMessage(
        created.trip.id,
        guestSessionId,
        initialPrompt,
        clientMessageId
      );
      commit(stateFromTripState(data, guestSessionId));
      void syncResearch(data.trip.id, guestSessionId, data.trip.status);
    } catch (error) {
      commit({
        ...stateFromCreate(created),
        messages: [optimisticMessage],
        isSending: false,
        error: failureMessage(error),
      });
    }
  }, [commit, syncResearch]);

  const runInitialization = useCallback(() => {
    initStartedRef.current = true;
    void initialize().catch((error: unknown) => {
      commit({
        ...stateRef.current,
        isSending: false,
        error: failureMessage(error),
      });
    });
  }, [commit, initialize]);

  useEffect(() => {
    if (initStartedRef.current) {
      return;
    }
    runInitialization();
  }, [runInitialization]);

  useEffect(() => {
    const applyLocation = () => {
      setView(workspaceViewFromSearch(window.location.search));
    };
    applyLocation();
    window.addEventListener('popstate', applyLocation);
    return () => window.removeEventListener('popstate', applyLocation);
  }, []);

  const selectView = useCallback((next: WorkspaceView) => {
    setView(next);
    setSidebarOpen(false);
    if (typeof window !== 'undefined') {
      window.history.pushState({}, '', workspaceHref(next));
    }
  }, []);

  const handleRetry = useCallback(() => {
    if (stateRef.current.isSending) {
      return;
    }
    initStartedRef.current = false;
    commit({ ...initialState(), isSending: true });
    runInitialization();
  }, [commit, runInitialization]);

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
      const trimmed = content.trim();
      const current = stateRef.current;
      if (
        !trimmed ||
        current.isSending ||
        !current.tripId ||
        !current.guestSessionId
      ) {
        return;
      }

      const clientMessageId = crypto.randomUUID();
      const optimisticMessage = makeMessage(
        'user',
        trimmed,
        `local-${clientMessageId}`
      );
      commit({
        ...current,
        messages: [...current.messages, optimisticMessage],
        isSending: true,
        error: null,
        aiNotice: null,
      });
      setStreamingContent('');

      const controller = new AbortController();
      abortControllerRef.current = controller;

      try {
        let streamText = '';
        const data = await sendTripMessageStream(
          current.tripId,
          current.guestSessionId,
          trimmed,
          clientMessageId,
          {
            signal: controller.signal,
            onDelta: (delta) => {
              streamText += delta;
              setStreamingContent(streamText);
            },
          }
        );
        abortControllerRef.current = null;
        setStreamingContent(null);
        commit(stateFromTripState(data, current.guestSessionId));
        void syncResearch(
          data.trip.id,
          current.guestSessionId,
          data.trip.status
        );
      } catch {
        if (controller.signal.aborted) {
          abortControllerRef.current = null;
          setStreamingContent(null);
          commit({
            ...stateRef.current,
            isSending: false,
          });
          return;
        }

        // Streaming failed (e.g. proxy or transport issue). Fall back to non-streaming endpoint.
        try {
          const fallbackData = await sendTripMessage(
            current.tripId,
            current.guestSessionId,
            trimmed,
            clientMessageId
          );
          abortControllerRef.current = null;
          setStreamingContent(null);
          commit(stateFromTripState(fallbackData, current.guestSessionId));
          void syncResearch(
            fallbackData.trip.id,
            current.guestSessionId,
            fallbackData.trip.status
          );
        } catch (fallbackError) {
          abortControllerRef.current = null;
          setStreamingContent(null);
          commit({
            ...stateRef.current,
            isSending: false,
            error: failureMessage(fallbackError),
          });
        }
      }
    },
    [commit, syncResearch]
  );

  const handleQuickReply = useCallback((value: string) => {
    if (stateRef.current.isSending) {
      return;
    }
    setInputValue(value);
  }, []);

  const handleUpdateField = useCallback(
    async (name: TripProfileFieldName, value: unknown) => {
      const current = stateRef.current;
      if (
        !current.tripId ||
        !current.guestSessionId ||
        current.isSending ||
        current.savingField
      ) {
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
      commit({
        ...current,
        profile: applyOptimisticField(current.profile, name, value),
        editField: null,
        savingField: name,
        error: null,
      });

      try {
        const data = await patchTripRequirements(
          current.tripId,
          guestSessionId,
          patch
        );
        commit(stateFromTripState(data, guestSessionId));
        void syncResearch(data.trip.id, guestSessionId, data.trip.status);
      } catch (error) {
        commit({
          ...stateRef.current,
          profile: rollbackProfile,
          savingField: null,
          error: failureMessage(error),
        });
      }
    },
    [commit, syncResearch]
  );

  const handleRetryResearch = useCallback(() => {
    const current = stateRef.current;
    if (!current.tripId || !current.guestSessionId) {
      return;
    }
    setResearchError(null);
    void beginResearch(current.tripId, current.guestSessionId);
  }, [beginResearch]);

  const [selectingOptionId, setSelectingOptionId] = useState<string | null>(null);
  const handleApproveProposal = useCallback(
    async (proposalId: string) => {
      const current = stateRef.current;
      if (!current.tripId || !current.guestSessionId) return;
      setProposalBusy('approve');
      try {
        const res = await approveItineraryProposal(
          current.tripId,
          proposalId,
          current.guestSessionId,
          current.activeProposal?.baseVersionNumber ?? null
        );
        const latest = stateRef.current;
        commit({
          ...latest,
          activeProposal: null,
          messages: [
            ...latest.messages,
            makeMessage(
              'assistant',
              `Applied the approved itinerary updates as v${res.itinerary.version_number}. Open the Itinerary or Budget tabs to review the updated schedule and costs.`
            ),
          ],
          error: null,
        });
        setItineraryVersionKey((k) => k + 1);
      } catch (err) {
        commit({
          ...stateRef.current,
          error: failureMessage(err),
        });
      } finally {
        setProposalBusy(null);
      }
    },
    [commit]
  );

  const handleRejectProposal = useCallback(
    async (proposalId: string) => {
      const current = stateRef.current;
      if (!current.tripId || !current.guestSessionId) return;
      setProposalBusy('reject');
      try {
        await rejectItineraryProposal(
          current.tripId,
          proposalId,
          current.guestSessionId
        );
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
        commit({
          ...stateRef.current,
          error: failureMessage(err),
        });
      } finally {
        setProposalBusy(null);
      }
    },
    [commit]
  );

  const handleReviseProposal = useCallback(
    async (proposalId: string, feedback: string) => {
      const current = stateRef.current;
      if (!current.tripId || !current.guestSessionId) return;
      setProposalBusy('revise');
      try {
        const revised = await reviseItineraryProposal(
          current.tripId,
          proposalId,
          current.guestSessionId,
          feedback
        );
        const mapped = mapItineraryProposalResponse(revised);
        const latest = stateRef.current;
        commit({
          ...latest,
          activeProposal: mapped,
          error: null,
        });
      } catch (err) {
        commit({
          ...stateRef.current,
          error: failureMessage(err),
        });
      } finally {
        setProposalBusy(null);
      }
    },
    [commit]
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
      if (!current.tripId || !current.guestSessionId) {
        return;
      }
      const targetId = selection.hotelId ?? selection.routeId ?? null;
      setSelectingOptionId(targetId);
      try {
        const updated = await selectResearchBookingOption(
          current.tripId,
          current.guestSessionId,
          {
            hotel_id: selection.hotelId ?? null,
            route_id: selection.routeId ?? null,
          }
        );
        const mapped = mapResearchResponse(updated);
        applyResearch({
          job: mapped.job,
          result: mapped.result ?? researchRef.current.result,
        });
      } catch (error) {
        setResearchError(failureMessage(error));
      } finally {
        setSelectingOptionId(null);
      }
    },
    [applyResearch]
  );

  const researchStatus = research.job?.status ?? null;
  const researchJobId = research.job?.id ?? null;
  const researchOutdated = isResearchOutdated(
    state.updatedAt,
    research.job?.createdAt ?? null
  );
  const tripId = state.tripId;
  const guestSessionId = state.guestSessionId;

  useEffect(() => {
    if (!tripId || !guestSessionId) {
      return;
    }
    if (!isResearchActive(researchStatus)) {
      return;
    }

    let cancelled = false;
    const poll = async () => {
      try {
        const latest = await getLatestResearch(tripId, guestSessionId);
        if (cancelled) {
          return;
        }
        const mapped = mapResearchResponse(latest);
        applyResearch({
          job: mapped.job,
          result: mapped.result ?? researchRef.current.result,
        });
        if (
          mapped.job?.status === 'completed' ||
          mapped.job?.status === 'failed'
        ) {
          // The worker adds exactly one completion or failure message.
          const refreshed = await getTrip(tripId, guestSessionId, 1);
          if (!cancelled) {
            commit(stateFromTripState(refreshed, guestSessionId));
          }
        }
      } catch {
        // Transient polling failures are retried on the next tick.
      }
    };

    void poll();
    const timer = setInterval(() => {
      void poll();
    }, RESEARCH_POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [
    tripId,
    guestSessionId,
    researchStatus,
    researchJobId,
    applyResearch,
    commit,
  ]);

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
            activeView={view}
            onSelectView={selectView}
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
          <header className="border-border bg-background/80 z-40 flex h-16 shrink-0 items-center justify-end border-b px-4 backdrop-blur-md">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setSidebarOpen(!sidebarOpen)}
              className="icon-button lg:hidden"
            >
              <Menu size={20} />
            </button>
            <div className="ml-auto flex items-center gap-2">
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

          {view === 'overview' ? (
            <AssistantChat
              messages={messages}
              isSending={isSending}
              streamingContent={streamingContent}
              onStopStreaming={handleStopStreaming}
              inputValue={inputValue}
              onInputChange={setInputValue}
              onSend={handleSend}
              currentQuestion={currentQuestion}
              onQuickReply={handleQuickReply}
              collectionStatus={collectionStatus}
              profile={profile}
              error={error}
              aiNotice={state.aiNotice}
              onRetry={state.tripId ? undefined : handleRetry}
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
          ) : view === 'research' ? (
            <ResearchView
              research={research}
              researchOutdated={researchOutdated}
              researchError={researchError}
              loading={!state.tripId && isSending}
              onRetryResearch={state.tripId ? handleRetryResearch : undefined}
              onSelectBookingOption={
                state.tripId ? handleSelectBookingOption : undefined
              }
              selectingOptionId={selectingOptionId}
              onGoToChat={() => selectView('overview')}
            />
          ) : view === 'attractions' ? (
            <AttractionsView
              research={research}
              loading={!state.tripId && isSending}
              onRetryResearch={state.tripId ? handleRetryResearch : undefined}
              onGoToChat={() => selectView('overview')}
            />
          ) : view === 'budget' ? (
            <BudgetView
              tripId={state.tripId}
              guestSessionId={state.guestSessionId}
              itineraryVersionKey={itineraryVersionKey}
              research={research}
              profile={profile}
              loading={!state.tripId && isSending}
              onRetryResearch={state.tripId ? handleRetryResearch : undefined}
              onGoToChat={() => selectView('overview')}
            />
          ) : (
            <ItineraryView
              tripId={state.tripId}
              guestSessionId={state.guestSessionId}
              research={research}
              loading={!state.tripId && isSending}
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
    </div>
  );
}
