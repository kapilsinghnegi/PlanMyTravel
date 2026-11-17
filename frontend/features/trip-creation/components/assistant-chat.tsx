'use client';

import type { ChatMessage } from '@/features/trip-creation/types';
import { Loader } from 'lucide-react';
import { ChatMessage as ChatMessageItem } from './chat-message';
import { ChatInput } from './chat-input';
import { cn } from '@/lib/utils';

interface AssistantChatProps {
  messages: ChatMessage[];
  isSending: boolean;
  inputValue: string;
  onInputChange: (value: string) => void;
  onSend: (content: string) => void;
}

export function AssistantChat({
  messages,
  isSending,
  inputValue,
  onInputChange,
  onSend,
}: AssistantChatProps) {
  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden">
      <div className="bg-background border-border sticky top-0 z-10 flex shrink-0 flex-col gap-1 border-b px-4 py-3">
        <h2 className="text-lg font-bold">Trip Assistant</h2>
        <p className="text-muted-foreground text-sm">
          Your personal travel consultant
        </p>
      </div>
      <div
        className={cn(
          'h-full flex-1 overflow-y-auto p-4',
          messages.length === 0 && !isSending
            ? 'flex items-center justify-center'
            : 'space-y-4'
        )}
        aria-label="Conversation"
        suppressHydrationWarning
      >
        {messages.map((message) => (
          <ChatMessageItem key={message.id} message={message} />
        ))}
        {isSending && (
          <div className="flex justify-start gap-3">
            <div className="bg-accent-soft text-accent flex size-7 items-center justify-center rounded-full">
              <Loader size={16} className="animate-spin" />
            </div>
            <div className="text-muted-foreground border-border bg-muted rounded-2xl border px-4 py-3 text-sm">
              Assistant is preparing your response…
            </div>
          </div>
        )}
        {messages.length === 0 && !isSending && (
          <div className="border-border text-muted-foreground flex min-h-60 w-full max-w-3xl flex-col items-center justify-center rounded-2xl border border-dashed p-6 text-center text-sm">
            Share a travel idea to start planning your trip.
          </div>
        )}
      </div>
      <ChatInput
        value={inputValue}
        onChange={onInputChange}
        onSend={onSend}
        disabled={isSending}
      />
    </div>
  );
}
