'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Info, Menu, Moon, Sun } from 'lucide-react';
import { useTheme } from 'next-themes';
import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';
import { AssistantChat } from '@/features/trip-creation/components/assistant-chat';
import { TripContextPanel } from '@/features/trip-creation/components/trip-context-panel';
import {
  generateMockResponse,
  buildTripContext,
  INITIAL_PROMPT_STORAGE_KEY,
} from '@/features/trip-creation/services/mock-assistant';
import type { ChatMessage, TripContext } from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

const MOCK_RESPONSE_DELAY_MS = 900;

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

export default function TripNewPage() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [contextPanelOpen, setContextPanelOpen] = useState(false);
  const [inputValue, setInputValue] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [context, setContext] = useState<TripContext>({
    destination: null,
    duration: null,
    interests: [],
    status: 'collecting',
  });
  const respondedToRef = useRef<string | null>(null);

  const [messages, setMessages] = useState<ChatMessage[]>(() => {
    const stored =
      typeof sessionStorage !== 'undefined'
        ? sessionStorage.getItem(INITIAL_PROMPT_STORAGE_KEY)
        : null;
    if (!stored) {
      return [];
    }
    return [
      {
        id: crypto.randomUUID(),
        role: 'user',
        content: stored,
        createdAt: new Date(),
      },
    ];
  });

  const initialPrompt =
    messages.find((message) => message.role === 'user')?.content ?? null;

  useEffect(() => {
    if (messages.length === 0) {
      return;
    }

    const last = messages[messages.length - 1];
    if (last.role !== 'user') {
      return;
    }
    if (respondedToRef.current === last.id) {
      return;
    }

    const nextContext = buildTripContext(
      messages
        .filter((message) => message.role === 'user')
        .map((message) => message.content)
        .join(' ')
    );
    setContext(nextContext);

    setIsSending(true);
    const timer = setTimeout(() => {
      const response = generateMockResponse(messages, nextContext);
      const assistantMessage: ChatMessage = {
        id: crypto.randomUUID(),
        role: 'assistant',
        content: response,
        createdAt: new Date(),
      };
      setMessages((previous) => [...previous, assistantMessage]);
      respondedToRef.current = last.id;
      setIsSending(false);
    }, MOCK_RESPONSE_DELAY_MS);

    return () => clearTimeout(timer);
  }, [messages]);

  const handleSend = useCallback((content: string) => {
    const trimmed = content.trim();
    if (!trimmed) {
      return;
    }

    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: 'user',
      content: trimmed,
      createdAt: new Date(),
    };
    setMessages((previous) => [...previous, userMessage]);
    respondedToRef.current = null;
  }, []);

  return (
    <div className="bg-background flex h-dvh flex-col overflow-hidden">
      <div className="relative min-h-0 min-w-0 flex-1 overflow-hidden">
        {/* Mobile Sidebar Backdrop */}
        {sidebarOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 lg:hidden"
            onClick={() => setSidebarOpen(false)}
          />
        )}
        {/* Mobile Context Panel Backdrop */}
        {contextPanelOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 lg:hidden"
            onClick={() => setContextPanelOpen(false)}
          />
        )}
        {/* Sidebar */}
        <nav
          className={cn(
            'border-border bg-sidebar fixed inset-y-0 left-0 z-50 flex transform flex-col border-r transition-all duration-300 ease-in-out',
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
        {/* Context Panel */}
        <aside
          className={cn(
            'border-border bg-sidebar fixed inset-y-0 right-0 z-30 flex w-80 transform flex-col border-l transition-transform duration-300 ease-in-out',
            'translate-x-full',
            contextPanelOpen && 'translate-x-0'
          )}
        >
          <TripContextPanel
            context={context}
            initialPrompt={initialPrompt}
            onClose={() => setContextPanelOpen(false)}
          />
        </aside>
        {/* Main Content */}
        <main
          className={cn(
            'flex h-full min-h-0 min-w-0 flex-col overflow-hidden transition-[margin] duration-300 ease-in-out',
            sidebarCollapsed ? 'lg:ml-20' : 'lg:ml-72',
            contextPanelOpen ? 'lg:mr-80' : 'lg:mr-0'
          )}
        >
          {/* Header */}
          <header className="border-border bg-background/80 z-60 flex h-16 shrink-0 items-center justify-end border-b px-4 backdrop-blur-md">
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
                <Info className="size-5 sm:mr-2 sm:size-4" />
                <span className="hidden sm:block">Trip details</span>
              </button>
            </div>
          </header>
          {/* Chat */}
          <AssistantChat
            messages={messages}
            isSending={isSending}
            inputValue={inputValue}
            onInputChange={setInputValue}
            onSend={handleSend}
          />
        </main>
      </div>
    </div>
  );
}
