'use client';

import * as React from 'react';
import { Compass, User } from 'lucide-react';

import type {
  ChatMessage as ChatMessageType,
  ResearchSource,
} from '@/features/trip-creation/types';
import {
  Message,
  MessageAvatar,
  MessageContent,
} from '@/components/ui/message';
import { Bubble, BubbleContent } from '@/components/ui/bubble';
import { InlineCitation } from './inline-citation';
import { MessageSources } from './message-sources';
import { cn } from '@/lib/utils';

interface ChatMessageProps {
  message: ChatMessageType;
}

function renderContentWithCitations(
  content: string,
  sources?: ResearchSource[],
  evidenceRefs?: ChatMessageType['evidenceRefs']
) {
  if (!sources || sources.length === 0) {
    return content;
  }

  const byId = new Map<string, ResearchSource>();
  const byNumber = new Map<string, ResearchSource>();
  sources.forEach((s, idx) => {
    byId.set(s.id.toLowerCase(), s);
    const numKey = String(s.citationNumber ?? idx + 1);
    byNumber.set(numKey, s);
  });

  const citationRegex = /\[(\d{1,3}|s[0-9a-f]{6,12})\]/gi;
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = citationRegex.exec(content)) !== null) {
    if (match.index > lastIndex) {
      parts.push(content.slice(lastIndex, match.index));
    }
    const rawToken = match[1];
    const source = byNumber.get(rawToken) || byId.get(rawToken.toLowerCase());
    if (source) {
      const matchingRefs = (evidenceRefs ?? []).filter(
        (r) => r.sourceId === source.id
      );
      const displayLabel =
        source.citationNumber ??
        (byNumber.get(rawToken) ? rawToken : undefined);
      parts.push(
        <InlineCitation
          key={`cite-${match.index}-${rawToken}`}
          source={source}
          evidenceRefs={matchingRefs}
          label={displayLabel}
        />
      );
    } else {
      parts.push(match[0]);
    }
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < content.length) {
    parts.push(content.slice(lastIndex));
  }

  return parts;
}

export function ChatMessage({ message }: ChatMessageProps) {
  const isUser = message.role === 'user';
  const hasSources = !isUser && message.sources && message.sources.length > 0;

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
      <MessageContent className="max-w-full min-w-0">
        <Bubble
          align={isUser ? 'end' : 'start'}
          variant={isUser ? 'muted' : 'outline'}
        >
          <BubbleContent className="text-sm leading-6 whitespace-pre-line">
            {renderContentWithCitations(
              message.content,
              message.sources,
              message.evidenceRefs
            )}
          </BubbleContent>
        </Bubble>
        {hasSources && <MessageSources sources={message.sources} />}
      </MessageContent>
    </Message>
  );
}
