'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Info, Menu, Moon, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';

import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';
import { AssistantChat } from '@/features/trip-creation/components/assistant-chat';
import { TripContextPanel } from '@/features/trip-creation/components/trip-context-panel';
import {
  apiMessagesToChatMessages,
  apiNextQuestionToQuestion,
  apiRequirementsToProfile,
  apiStatusToCollectionStatus,
  profileUpdateToPatch,
} from '@/features/trip-creation/services/trip-mapping';
import {
  clearStoredTripId,
  createTrip,
  getStoredGuestSessionId,
  getStoredTripId,
  getTrip,
  patchTripRequirements,
  sendTripMessage,
  storeGuestSessionId,
  storeTripId,
  TripApiError,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import { emptyProfile } from '@/features/trip-creation/types';
import type {
  ApiCreateTripResponse,
  ApiTripState,
  ChatMessage,
  CollectionStatus,
  TripProfile,
  TripProfileFieldName,
  TripQuestion,
} from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

const INITIAL_PROMPT_STORAGE_KEY = 'planmytravel:initial-prompt';

interface WorkspaceState {
  tripId: string | null;
  guestSessionId: string | null;
  messages: ChatMessage[];
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  currentQuestion: TripQuestion | null;
  isSending: boolean;
  editField: TripProfileFieldName | null;
  error: string | null;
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
    editField: null,
    error: null,
  };
}

function stateFromCreate(data: ApiCreateTripResponse): WorkspaceState {
  return stateFromTripState(
    {
      trip: data.trip,
      messages: data.messages,
      next_question: data.next_question,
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
    editField: null,
    error: null,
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
    } catch (error) {
      commit({
        ...stateFromCreate(created),
        messages: [optimisticMessage],
        isSending: false,
        error: failureMessage(error),
      });
    }
  }, [commit]);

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

  const handleRetry = useCallback(() => {
    if (stateRef.current.isSending) {
      return;
    }
    initStartedRef.current = false;
    commit({ ...initialState(), isSending: true });
    runInitialization();
  }, [commit, runInitialization]);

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
      });

      try {
        const data = await sendTripMessage(
          current.tripId,
          current.guestSessionId,
          trimmed,
          clientMessageId
        );
        commit(stateFromTripState(data, current.guestSessionId));
      } catch (error) {
        commit({
          ...stateRef.current,
          isSending: false,
          error: failureMessage(error),
        });
      }
    },
    [commit]
  );

  const handleUpdateField = useCallback(
    async (name: TripProfileFieldName, value: unknown) => {
      const current = stateRef.current;
      if (!current.tripId || !current.guestSessionId || current.isSending) {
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

      commit({
        ...current,
        editField: null,
        isSending: true,
        error: null,
      });

      try {
        const data = await patchTripRequirements(
          current.tripId,
          current.guestSessionId,
          update.patch
        );
        commit(stateFromTripState(data, current.guestSessionId));
      } catch (error) {
        commit({
          ...stateRef.current,
          isSending: false,
          error: failureMessage(error),
        });
      }
    },
    [commit]
  );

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

          <AssistantChat
            messages={messages}
            isSending={isSending}
            inputValue={inputValue}
            onInputChange={setInputValue}
            onSend={handleSend}
            currentQuestion={currentQuestion}
            onQuickReply={(value) => {
              setInputValue(value);
            }}
            collectionStatus={collectionStatus}
            error={error}
            onRetry={state.tripId ? undefined : handleRetry}
          />
        </main>
      </div>
    </div>
  );
}
