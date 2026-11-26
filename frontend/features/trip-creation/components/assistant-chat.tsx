'use client';

import type {
  ApiAINotice,
  ChatMessage,
  ResearchState,
  TripProfile,
  TripQuestion,
} from '@/features/trip-creation/types';
import { buildSuggestions } from '@/features/trip-creation/services/chat-suggestions';
import { researchViewState } from '@/features/trip-creation/services/research-mapping';
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from '@/components/ui/message-scroller';
import {
  Message,
  MessageAvatar,
  MessageContent,
} from '@/components/ui/message';
import { Bubble, BubbleContent } from '@/components/ui/bubble';
import { ChatMessage as ChatMessageItem } from './chat-message';
import { ChatInput } from './chat-input';
import { TripConfirmation } from './trip-confirmation';
import { Suggestion, Suggestions } from '@/components/ui/suggestion';
import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
} from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { Compass, Square } from 'lucide-react';
import type {
  ConflictResolutionDecision,
  ItineraryEditProposal,
} from '../types/itinerary';
import { ItineraryProposalCard } from './itinerary-proposal-card';

interface AssistantChatProps {
  messages: ChatMessage[];
  isSending: boolean;
  streamingContent?: string | null;
  onStopStreaming?: () => void;
  inputValue: string;
  onInputChange: (value: string) => void;
  onSend: (content: string) => void;
  currentQuestion: TripQuestion | null;
  onQuickReply?: (value: string) => void;
  backendSuggestions?: string[];
  collectionStatus: 'collecting' | 'confirming' | 'confirmed';
  profile: TripProfile;
  error: string | null;
  aiNotice: ApiAINotice | null;
  onRetry?: () => void;
  research: ResearchState;
  activeProposal?: ItineraryEditProposal | null;
  isApplyingProposal?: boolean;
  isRejectingProposal?: boolean;
  isRevisingProposal?: boolean;
  onApproveProposal?: (
    proposalId: string,
    conflictResolutions?: Record<string, ConflictResolutionDecision>,
    idempotencyKey?: string
  ) => void | Promise<void>;
  onRejectProposal?: (proposalId: string) => void | Promise<void>;
  onReviseProposal?: (
    proposalId: string,
    feedback: string
  ) => void | Promise<void>;
  onOpenItinerary?: () => void;
}

export function AssistantChat({
  messages,
  isSending,
  streamingContent,
  onStopStreaming,
  inputValue,
  onInputChange,
  onSend,
  currentQuestion,
  onQuickReply,
  backendSuggestions,
  collectionStatus,
  profile,
  error,
  aiNotice,
  onRetry,
  research,
  activeProposal = null,
  isApplyingProposal = false,
  isRejectingProposal = false,
  isRevisingProposal = false,
  onApproveProposal,
  onRejectProposal,
  onReviseProposal,
  onOpenItinerary,
}: AssistantChatProps) {
  const lastMessage = messages[messages.length - 1];
  const { hasResult: hasResearchResult } = researchViewState(research);
  const suggestions = buildSuggestions({
    collectionStatus,
    currentQuestion,
    profile,
    isSending,
    lastRole: lastMessage?.role ?? null,
    researchStarted: research.job !== null,
    hasResearchResult,
    backendSuggestions,
  });
  const handleSuggestionSelect = (value: string) => {
    if (isSending) return;
    if (onQuickReply) {
      onQuickReply(value);
      return;
    }
    onSend(value);
  };
  const showConfirmation = collectionStatus === 'confirming' && !isSending;

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <div className="bg-background border-border z-10 flex shrink-0 flex-col gap-1 border-b px-4 py-3">
        <h2 className="text-lg font-bold">Trip Assistant</h2>
        <p className="text-muted-foreground text-sm">
          Your personal travel consultant
        </p>
      </div>

      {(error || aiNotice) && (
        <div className="flex shrink-0 flex-col gap-2 px-4 pt-4">
          {error && (
            <Alert variant="destructive" className="w-full max-w-2xl">
              <AlertTitle>We hit a snag</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
              {onRetry && (
                <AlertAction>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={onRetry}
                  >
                    Try again
                  </Button>
                </AlertAction>
              )}
            </Alert>
          )}
          {aiNotice && (
            <Alert className="w-full max-w-2xl">
              <AlertTitle>Assistant notice</AlertTitle>
              <AlertDescription>{aiNotice.message}</AlertDescription>
            </Alert>
          )}
        </div>
      )}

      <div className="min-h-0 flex-1" aria-label="Conversation">
        <MessageScrollerProvider autoScroll defaultScrollPosition="end">
          <MessageScroller>
            <MessageScrollerViewport className="px-4 py-3">
              <MessageScrollerContent className="gap-4">
                {messages.length === 0 && !isSending && (
                  <Alert className="w-full max-w-md">
                    <Compass />
                    <AlertDescription className="text-primary">
                      Share a travel idea to start planning your trip.
                    </AlertDescription>
                  </Alert>
                )}

                {messages.map((message) => (
                  <MessageScrollerItem
                    key={message.id}
                    messageId={message.id}
                    scrollAnchor={message.role === 'user'}
                  >
                    <ChatMessageItem message={message} />
                  </MessageScrollerItem>
                ))}

                {isSending && (
                  <MessageScrollerItem>
                    <Message align="start">
                      <MessageAvatar className="bg-accent-soft text-accent size-8">
                        <Compass size={16} />
                      </MessageAvatar>
                      <MessageContent>
                        <Bubble variant="outline">
                          <BubbleContent className="text-sm leading-6">
                            {streamingContent ? (
                              <div className="flex flex-col gap-2">
                                <span className="whitespace-pre-line">
                                  {streamingContent}
                                </span>
                                {onStopStreaming && (
                                  <div className="flex justify-start pt-1">
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="xs"
                                      onClick={onStopStreaming}
                                      className="text-muted-foreground hover:text-foreground h-6 gap-1 text-xs"
                                    >
                                      <Square className="size-2.5 fill-current" />
                                      Stop response
                                    </Button>
                                  </div>
                                )}
                              </div>
                            ) : (
                              <div className="text-muted-foreground flex items-center gap-2">
                                <Spinner />
                                Assistant is thinking…
                              </div>
                            )}
                          </BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                )}

                {showConfirmation && (
                  <MessageScrollerItem>
                    <TripConfirmation
                      profile={profile}
                      disabled={isSending}
                      onConfirm={() => onSend("Yes, that's right")}
                      onChange={() => onSend('I want to change something')}
                    />
                  </MessageScrollerItem>
                )}

                {activeProposal &&
                  onApproveProposal &&
                  onRejectProposal &&
                  onReviseProposal && (
                    <MessageScrollerItem>
                      <ItineraryProposalCard
                        proposal={activeProposal}
                        isApplying={isApplyingProposal}
                        isRejecting={isRejectingProposal}
                        isRevising={isRevisingProposal}
                        onApprove={onApproveProposal}
                        onReject={onRejectProposal}
                        onRevise={onReviseProposal}
                        onOpenItinerary={onOpenItinerary}
                        compact
                      />
                    </MessageScrollerItem>
                  )}
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton />
          </MessageScroller>
        </MessageScrollerProvider>
      </div>

      {suggestions.length > 0 && (
        <div className="border-border/60 bg-background/80 shrink-0 border-t px-4 pt-2 pb-1">
          <Suggestions aria-label="Suggested responses">
            {suggestions.map((suggestion) => (
              <Suggestion
                key={suggestion}
                suggestion={suggestion}
                disabled={isSending}
                onClick={handleSuggestionSelect}
              />
            ))}
          </Suggestions>
        </div>
      )}

      <ChatInput
        value={inputValue}
        onChange={onInputChange}
        onSend={onSend}
        disabled={isSending}
      />
    </div>
  );
}
