'use client';

import type { ChatMessage } from '@/features/trip-creation/types';
import {
  Message,
  MessageAvatar,
  MessageContent,
} from '@/components/ui/message';
import { Bubble, BubbleContent } from '@/components/ui/bubble';
import { Compass, User } from 'lucide-react';
import { cn } from '@/lib/utils';

interface ChatMessageProps {
  message: ChatMessage;
}

export function ChatMessage({ message }: ChatMessageProps) {
  const isUser = message.role === 'user';

  return (
    <Message align={isUser ? 'end' : 'start'} className="min-w-0">
      <MessageAvatar
        className={cn(
          'size-8',
          isUser
            ? 'bg-primary text-primary-foreground'
            : 'bg-accent-soft text-accent'
        )}
      >
        {!isUser ? <Compass size={16} /> : <User size={16} />}
      </MessageAvatar>
      <MessageContent className="min-w-0">
        <Bubble
          align={isUser ? 'end' : 'start'}
          variant={isUser ? 'muted' : 'outline'}
        >
          <BubbleContent className="text-sm leading-6 whitespace-pre-line">
            {message.content}
          </BubbleContent>
        </Bubble>
      </MessageContent>
    </Message>
  );
}
