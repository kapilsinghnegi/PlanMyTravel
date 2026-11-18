'use client';

import { Fragment } from 'react';
import type { ChatMessage, TripQuestion } from '@/features/trip-creation/types';
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from '@/components/ui/message-scroller';
import { Message, MessageAvatar, MessageContent } from '@/components/ui/message';
import { Bubble, BubbleContent } from '@/components/ui/bubble';
import { ChatMessage as ChatMessageItem } from './chat-message';
import { ChatInput } from './chat-input';
import { QuickReplies } from './quick-replies';
import { Alert, AlertAction, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Compass } from 'lucide-react';

interface AssistantChatProps {
  messages: ChatMessage[];
  isSending: boolean;
  inputValue: string;
  onInputChange: (value: string) => void;
  onSend: (content: string) => void;
  currentQuestion: TripQuestion | null;
  onQuickReply: (value: string) => void;
  collectionStatus: 'collecting' | 'confirming' | 'confirmed';
  error: string | null;
  onRetry?: () => void;
}

export function AssistantChat({
  messages,
  isSending,
  inputValue,
  onInputChange,
  onSend,
  currentQuestion,
  onQuickReply,
  collectionStatus,
  error,
  onRetry,
}: AssistantChatProps) {
  const lastMessage = messages[messages.length - 1];
  const showQuickReplies =
    !!currentQuestion &&
    collectionStatus === 'collecting' &&
    lastMessage?.role === 'assistant' &&
    !isSending;

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden">
      <div className="bg-background border-border sticky top-0 z-10 flex shrink-0 flex-col gap-1 border-b px-4 py-3">
        <h2 className="text-lg font-bold">Trip Assistant</h2>
        <p className="text-muted-foreground text-sm">
          Your personal travel consultant
        </p>
      </div>
      {error && (
        <div className="px-4 pt-4">
          <Alert variant="destructive" className="w-full max-w-xl">
            <AlertTitle>We hit a snag</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
            {onRetry && (
              <AlertAction>
                <Button type="button" size="sm" variant="outline" onClick={onRetry}>
                  Try again
                </Button>
              </AlertAction>
            )}
          </Alert>
        </div>
      )}
      <div className="min-h-0 flex-1" aria-label="Conversation">
        {messages.length === 0 && !isSending && (
          <div className="p-4">
            <Alert variant="default" className="w-full max-w-md">
              <Compass />
              <AlertDescription className="text-primary">
                Share a travel idea to start planning your trip.
              </AlertDescription>
            </Alert>
          </div>
        )}
        <MessageScrollerProvider autoScroll>
          <MessageScroller>
            <MessageScrollerViewport className="p-4">
              <MessageScrollerContent>
                {messages.map((message) => (
                  <Fragment key={message.id}>
                    <MessageScrollerItem
                      messageId={message.id}
                      scrollAnchor={message.role === 'user'}
                    >
                      <ChatMessageItem message={message} />
                    </MessageScrollerItem>
                  </Fragment>
                ))}
                {isSending && (
                  <MessageScrollerItem>
                    <Message align="start">
                      <MessageAvatar className="bg-accent-soft text-accent size-8">
                        <Compass size={16} />
                      </MessageAvatar>
                      <MessageContent>
                        <Bubble variant="outline">
                          <BubbleContent className="text-muted-foreground text-sm">
                            Assistant is thinking…
                          </BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                )}
                {showQuickReplies && currentQuestion && (
                  <MessageScrollerItem>
                    <div className="max-w-xl">
                      <p className="text-muted-foreground mb-2 text-xs font-semibold tracking-wider uppercase">
                        Suggested replies
                      </p>
                      <QuickReplies
                        question={currentQuestion}
                        onSelect={onQuickReply}
                        disabled={isSending}
                      />
                    </div>
                  </MessageScrollerItem>
                )}
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton />
          </MessageScroller>
        </MessageScrollerProvider>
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
