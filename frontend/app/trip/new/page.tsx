'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Info, Menu, Moon, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';

import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';
import { AssistantChat } from '@/features/trip-creation/components/assistant-chat';
import { TripContextPanel } from '@/features/trip-creation/components/trip-context-panel';
import {
  buildResearchErrorMessage,
  buildResultsIntroMessage,
  initialState as createInitialState,
  isCoreComplete,
  parseBudgetValue,
  selectNextQuestion,
} from '@/features/trip-creation/services/conversation-engine';
import { processUserMessage } from '@/features/trip-creation/services/conversation-flow';
import type { ResearchRequest } from '@/features/trip-creation/services/conversation-flow';
import {
  applyResearchEvent,
  buildInitialStages,
  determineAffectedStages,
  mergeResearchResults,
  researchService,
} from '@/features/trip-creation/services/research-service';
import type {
  BudgetValue,
  ChatMessage,
  CollectionStatus,
  ResearchResult,
  TripProfile,
  TripProfileFieldName,
  TripWorkspaceState,
} from '@/features/trip-creation/types';
import { fieldLabel } from '@/features/trip-creation/types';
import type {
  ResearchRun,
  ResearchStage,
} from '@/features/trip-creation/types/research';
import { RESEARCH_STAGES } from '@/features/trip-creation/types/research';
import { cn } from '@/lib/utils';

const MOCK_RESPONSE_DELAY_MS = 900;
const INITIAL_PROMPT_STORAGE_KEY = 'planmytravel:initial-prompt';
const WORKSPACE_STORAGE_KEY = 'planmytravel:v2:workspace';

const COLLECTION_STATUSES: CollectionStatus[] = [
  'collecting',
  'confirming',
  'confirmed',
  'researching',
  'research-completed',
  'research-failed',
];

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

function makeMessage(role: ChatMessage['role'], content: string): ChatMessage {
  return {
    id: crypto.randomUUID(),
    role,
    content,
    createdAt: new Date(),
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function reviveDate(value: unknown): Date {
  const date = value instanceof Date ? value : new Date(String(value));
  return Number.isNaN(date.getTime()) ? new Date() : date;
}

function reviveProfile(profile: TripProfile): TripProfile {
  const entries = Object.entries(profile).map(([name, field]) => [
    name,
    { ...field, updatedAt: reviveDate(field.updatedAt) },
  ]);
  return Object.fromEntries(entries) as TripProfile;
}

function reviveStage(stage: ResearchStage): ResearchStage {
  return {
    ...stage,
    startedAt: stage.startedAt ? reviveDate(stage.startedAt) : null,
    completedAt: stage.completedAt ? reviveDate(stage.completedAt) : null,
    tools: stage.tools.map((tool) => ({
      ...tool,
      startedAt: reviveDate(tool.startedAt),
      completedAt: tool.completedAt ? reviveDate(tool.completedAt) : null,
    })),
  };
}

function reviveRun(run: ResearchRun): ResearchRun {
  return {
    ...run,
    startedAt: reviveDate(run.startedAt),
    completedAt: run.completedAt ? reviveDate(run.completedAt) : null,
    stages: run.stages.map(reviveStage),
  };
}

interface StoredWorkspace {
  version: number;
  messages: ChatMessage[];
  profile: TripProfile;
  collectionStatus: CollectionStatus;
  researchRuns: ResearchRun[];
  researchResult: ResearchResult | null;
}

function loadWorkspace(): TripWorkspaceState | null {
  if (typeof sessionStorage === 'undefined') {
    return null;
  }

  try {
    const raw = sessionStorage.getItem(WORKSPACE_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || parsed.version !== 2) {
      return null;
    }
    if (
      !Array.isArray(parsed.messages) ||
      !isRecord(parsed.profile) ||
      !Array.isArray(parsed.researchRuns) ||
      typeof parsed.collectionStatus !== 'string'
    ) {
      return null;
    }

    const stored = parsed as unknown as StoredWorkspace;
    const status = COLLECTION_STATUSES.includes(stored.collectionStatus)
      ? stored.collectionStatus
      : 'collecting';
    const runs = stored.researchRuns.map(reviveRun);
    const messages = stored.messages.map((message) => ({
      ...message,
      createdAt: reviveDate(message.createdAt),
    }));

    // Research cannot resume after a reload. Surface the interruption instead
    // of silently re-running or showing a stuck activity.
    if (status === 'researching' || status === 'confirmed') {
      const interrupted = runs.map((run) =>
        run.status === 'running' || run.status === 'pending'
          ? { ...run, status: 'failed' as const, error: 'Interrupted', completedAt: new Date() }
          : run
      );
      return {
        messages: [
          ...messages,
          makeMessage('assistant', buildResearchErrorMessage()),
        ],
        profile: reviveProfile(stored.profile),
        collectionStatus: 'research-failed',
        currentQuestion: null,
        isSending: false,
        editField: null,
        skippedFields: new Set(),
        researchRuns: interrupted,
        researchResult: stored.researchResult ?? null,
        researchError: 'Interrupted',
      };
    }

    return {
      messages,
      profile: reviveProfile(stored.profile),
      collectionStatus: status,
      currentQuestion:
        status === 'collecting'
          ? selectNextQuestion(reviveProfile(stored.profile), new Set())
          : null,
      isSending: false,
      editField: null,
      skippedFields: new Set(),
      researchRuns: runs,
      researchResult: stored.researchResult ?? null,
      researchError: null,
    };
  } catch {
    return null;
  }
}

function saveWorkspace(state: TripWorkspaceState) {
  if (typeof sessionStorage === 'undefined') {
    return;
  }
  try {
    sessionStorage.setItem(
      WORKSPACE_STORAGE_KEY,
      JSON.stringify({
        version: 2,
        messages: state.messages,
        profile: state.profile,
        collectionStatus: state.collectionStatus,
        researchRuns: state.researchRuns,
        researchResult: state.researchResult,
      })
    );
  } catch {
    // Session storage is best-effort for guest sessions.
  }
}

function latestCompletedResult(runs: ResearchRun[]): ResearchResult | null {
  for (let index = runs.length - 1; index >= 0; index -= 1) {
    const run = runs[index];
    if (run.status === 'completed' && run.result) {
      return run.result;
    }
  }
  return null;
}

function normalizeFieldValue(
  name: TripProfileFieldName,
  value: unknown,
  profile: TripProfile
): unknown {
  if (name === 'travellers') {
    const count =
      typeof value === 'number' ? value : parseInt(String(value), 10);
    return Number.isFinite(count) && count > 0 ? count : undefined;
  }

  if (name === 'budget') {
    if (isRecord(value)) {
      return value as unknown as BudgetValue;
    }
    return parseBudgetValue(String(value), profile.budget.value) ?? undefined;
  }

  if (name === 'interests' || name === 'specialRequirements') {
    if (Array.isArray(value)) {
      return value.filter((item): item is string => typeof item === 'string');
    }
    return String(value)
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
  }

  return typeof value === 'string' ? value.trim() : value;
}

function buildInitialWorkspace(): TripWorkspaceState {
  const storedPrompt =
    typeof sessionStorage !== 'undefined'
      ? sessionStorage.getItem(INITIAL_PROMPT_STORAGE_KEY)
      : null;

  if (storedPrompt) {
    return createInitialState(storedPrompt);
  }

  return loadWorkspace() ?? createInitialState(null);
}

export default function TripNewPage() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [contextPanelOpen, setContextPanelOpen] = useState(false);
  const [inputValue, setInputValue] = useState('');
  const [state, setState] = useState<TripWorkspaceState>(buildInitialWorkspace);
  const stateRef = useRef(state);
  const processedTurnsRef = useRef<Set<string>>(new Set());
  const activeRunIdRef = useRef<string | null>(null);
  const responseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const {
    messages,
    profile,
    collectionStatus,
    currentQuestion,
    researchRuns,
    editField,
    isSending,
  } = state;

  const commit = useCallback((next: TripWorkspaceState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  const startResearch = useCallback(
    (request: ResearchRequest, anchorMessageId: string) => {
      const current = stateRef.current;
      const alreadyRunning = current.researchRuns.some(
        (run) => run.status === 'running' || run.status === 'pending'
      );
      if (alreadyRunning || activeRunIdRef.current) {
        return;
      }

      const runId = crypto.randomUUID();
      const previousResult =
        latestCompletedResult(current.researchRuns) ?? current.researchResult;
      const run: ResearchRun = {
        id: runId,
        status: 'running',
        scope: request.stages,
        stages: buildInitialStages(),
        afterMessageId: anchorMessageId,
        resultsMessageId: null,
        result: null,
        error: null,
        startedAt: new Date(),
        completedAt: null,
      };

      activeRunIdRef.current = runId;
      commit({
        ...current,
        collectionStatus: 'researching',
        currentQuestion: null,
        researchRuns: [...current.researchRuns, run],
        researchError: null,
      });

      void researchService
        .startResearch(current.profile, {
          stages: request.stages,
          onEvent: (event) => {
            if (activeRunIdRef.current !== runId) {
              return;
            }
            const latest = stateRef.current;
            commit({
              ...latest,
              researchRuns: latest.researchRuns.map((item) =>
                item.id === runId ? applyResearchEvent(item, event) : item
              ),
            });
          },
        })
        .then(({ state: researchState, error }) => {
          if (activeRunIdRef.current !== runId) {
            return;
          }
          activeRunIdRef.current = null;

          if (error) {
            const failureMessage = makeMessage(
              'assistant',
              buildResearchErrorMessage()
            );
            const latest = stateRef.current;
            commit({
              ...latest,
              messages: [...latest.messages, failureMessage],
              collectionStatus: 'research-failed',
              currentQuestion: null,
              researchRuns: latest.researchRuns.map((item) =>
                item.id === runId
                  ? {
                      ...item,
                      status: 'failed' as const,
                      stages: researchState.stages,
                      error,
                      completedAt: new Date(),
                    }
                  : item
              ),
              researchError: error,
            });
            return;
          }

          const freshResult = researchService.getResearchResults(
            researchState,
            current.profile
          );
          const mergedResult =
            previousResult && request.scope === 'partial'
              ? mergeResearchResults(
                  previousResult,
                  freshResult,
                  request.stages
                )
              : freshResult;

          const introMessage = makeMessage(
            'assistant',
            buildResultsIntroMessage(current.profile, request.scope)
          );
          const latest = stateRef.current;

          commit({
            ...latest,
            messages: [...latest.messages, introMessage],
            collectionStatus: 'research-completed',
            currentQuestion: null,
            researchRuns: latest.researchRuns.map((item) =>
              item.id === runId
                ? {
                    ...item,
                    status: 'completed' as const,
                    stages: researchState.stages,
                    result: mergedResult,
                    resultsMessageId: introMessage.id,
                    completedAt: new Date(),
                    error: null,
                  }
                : item
            ),
            researchResult: mergedResult,
            researchError: null,
          });
        });
    },
    [commit]
  );

  const runTurn = useCallback(
    (userMessage: ChatMessage) => {
      if (processedTurnsRef.current.has(userMessage.id)) {
        return;
      }
      processedTurnsRef.current.add(userMessage.id);

      const current = stateRef.current;
      const outcome = processUserMessage(
        {
          profile: current.profile,
          collectionStatus: current.collectionStatus,
          currentQuestion: current.currentQuestion,
          skippedFields: current.skippedFields,
          hasAssistantReply: current.messages.some(
            (message) => message.role === 'assistant'
          ),
          lastResearchScope: current.researchRuns.at(-1)?.scope,
        },
        userMessage.content
      );

      const reply = makeMessage('assistant', outcome.reply);
      commit({
        ...current,
        messages: [...current.messages, reply],
        profile: outcome.profile,
        collectionStatus: outcome.collectionStatus,
        currentQuestion: outcome.currentQuestion,
        isSending: false,
      });

      if (outcome.research) {
        startResearch(outcome.research, reply.id);
      }
    },
    [commit, startResearch]
  );

  // Reply to the opening prompt (or to a restored unanswered message) once.
  useEffect(() => {
    const last = messages[messages.length - 1];

    if (last?.role !== 'user' || isSending) {
      return;
    }
    if (processedTurnsRef.current.has(last.id)) {
      return;
    }

    const timer = setTimeout(() => runTurn(last), MOCK_RESPONSE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [messages, isSending, runTurn]);

  // The landing-page prompt is consumed on mount so a refresh restores instead
  // of restarting the conversation.
  useEffect(() => {
    sessionStorage.removeItem(INITIAL_PROMPT_STORAGE_KEY);
    return () => {
      if (responseTimerRef.current) {
        clearTimeout(responseTimerRef.current);
        responseTimerRef.current = null;
      }
      researchService.abort();
    };
  }, []);

  useEffect(() => {
    saveWorkspace(state);
  }, [state]);

  const handleSend = useCallback(
    (content: string) => {
      const trimmed = content.trim();
      const current = stateRef.current;
      if (!trimmed || current.isSending) {
        return;
      }

      const userMessage = makeMessage('user', trimmed);
      commit({
        ...current,
        messages: [...current.messages, userMessage],
        isSending: true,
      });

      if (responseTimerRef.current) {
        clearTimeout(responseTimerRef.current);
      }
      responseTimerRef.current = setTimeout(() => {
        responseTimerRef.current = null;
        runTurn(userMessage);
      }, MOCK_RESPONSE_DELAY_MS);
    },
    [commit, runTurn]
  );

  const handleUpdateField = useCallback(
    (name: TripProfileFieldName, value: unknown) => {
      const current = stateRef.current;
      const typedValue = normalizeFieldValue(name, value, current.profile);
      if (typedValue === undefined) {
        return;
      }

      const nextProfile: TripProfile = {
        ...current.profile,
        [name]: {
          value: typedValue,
          status: 'known',
          source: 'user',
          updatedAt: new Date(),
        },
      } as TripProfile;

      const affected = determineAffectedStages(current.profile, nextProfile);
      const complete = isCoreComplete(nextProfile);
      const nextStatus: CollectionStatus =
        current.collectionStatus === 'researching'
          ? 'researching'
          : current.collectionStatus === 'research-completed'
            ? 'research-completed'
            : complete
              ? 'confirming'
              : 'collecting';
      const nextQuestion =
        nextStatus === 'collecting'
          ? selectNextQuestion(nextProfile, current.skippedFields)
          : null;

      commit({
        ...current,
        profile: nextProfile,
        collectionStatus: nextStatus,
        currentQuestion: nextQuestion,
        editField: null,
      });

      if (
        current.collectionStatus === 'research-completed' &&
        affected.length > 0
      ) {
        const note = makeMessage(
          'assistant',
          `I've updated ${fieldLabel(name).toLowerCase()}. I'll refresh the research affected by that change now.`
        );
        const latest = stateRef.current;
        commit({
          ...latest,
          messages: [...latest.messages, note],
          collectionStatus: 'researching',
          currentQuestion: null,
        });
        startResearch(
          {
            scope:
              affected.length === RESEARCH_STAGES.length ? 'full' : 'partial',
            stages: affected,
          },
          note.id
        );
      }
    },
    [commit, startResearch]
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
            researchRuns={researchRuns}
            isSending={isSending}
            inputValue={inputValue}
            onInputChange={setInputValue}
            onSend={handleSend}
            currentQuestion={currentQuestion}
            onQuickReply={(value) => {
              setInputValue(value);
            }}
            collectionStatus={collectionStatus}
          />
        </main>
      </div>
    </div>
  );
}
