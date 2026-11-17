'use client';

import type { ChatMessage } from '@/features/trip-creation/types';
import { Compass, User } from 'lucide-react';
import { cn } from '@/lib/utils';

interface ChatMessageProps {
  message: ChatMessage;
}

export function ChatMessage({ message }: ChatMessageProps) {
  const isUser = message.role === 'user';

  return (
    <div className={cn('flex gap-3', isUser ? 'justify-end' : 'justify-start')}>
      {!isUser && (
        <div className="bg-accent-soft text-accent flex size-7 items-center justify-center rounded-full">
          <Compass size={16} />
        </div>
      )}
      <div
        className={cn(
          'max-w-[82%] rounded-2xl border px-4 py-3 text-sm leading-6 whitespace-pre-line shadow-sm',
          isUser
            ? 'bg-primary text-primary-foreground border-transparent'
            : 'bg-muted border-border text-foreground'
        )}
      >
        {message.content}
      </div>
      {isUser && (
        <div className="bg-primary text-primary-foreground flex size-7 items-center justify-center rounded-full">
          <User size={16} />
        </div>
      )}
    </div>
  );
}
