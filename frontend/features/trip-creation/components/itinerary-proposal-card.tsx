'use client';

import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CalendarDays,
  Check,
  Clock,
  Lock,
  MessageSquarePlus,
  ShieldAlert,
  Sparkles,
  Wallet,
  X,
} from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Separator } from '@/components/ui/separator';
import { Textarea } from '@/components/ui/textarea';
import { formatResearchMoney } from '@/features/trip-creation/services/research-mapping';
import type {
  ApiPreviewDiffItem,
  ConflictResolutionDecision,
  ItineraryEditProposal,
  ProposalStatus,
} from '@/features/trip-creation/types/itinerary';
import { cn } from '@/lib/utils';

export interface ItineraryProposalCardProps {
  proposal: ItineraryEditProposal;
  activeVersionNumber?: number | null;
  isApplying?: boolean;
  isRejecting?: boolean;
  isRevising?: boolean;
  onApprove: (
    proposalId: string,
    conflictResolutions?: Record<string, ConflictResolutionDecision>,
    idempotencyKey?: string
  ) => void | Promise<void>;
  onReject: (proposalId: string) => void | Promise<void>;
  onRevise: (proposalId: string, feedback: string) => void | Promise<void>;
  onOpenItinerary?: () => void;
  compact?: boolean;
}

function changeTypeBadgeProps(changeType: string): {
  label: string;
  variant: 'default' | 'secondary' | 'destructive' | 'outline';
  className?: string;
} {
  switch (changeType) {
    case 'added':
      return {
        label: 'Added',
        variant: 'secondary',
        className: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
      };
    case 'removed':
      return {
        label: 'Removed',
        variant: 'destructive',
      };
    case 'moved':
      return {
        label: 'Moved',
        variant: 'secondary',
        className: 'bg-sky-500/15 text-sky-700 dark:text-sky-300',
      };
    case 'reordered':
      return {
        label: 'Reordered',
        variant: 'outline',
      };
    case 'modified':
    default:
      return {
        label: 'Modified',
        variant: 'secondary',
        className: 'bg-amber-500/15 text-amber-800 dark:text-amber-300',
      };
  }
}

function statusBadgeProps(
  status: ProposalStatus,
  isStaleVersion: boolean
): {
  label: string;
  variant: 'default' | 'secondary' | 'destructive' | 'outline';
} {
  if (
    status === 'expired' ||
    ((status === 'pending' || status === 'superseded') && isStaleVersion)
  ) {
    return { label: 'Outdated — Regenerate Required', variant: 'destructive' };
  }
  switch (status) {
    case 'approved':
      return { label: 'Applied', variant: 'secondary' };
    case 'rejected':
      return { label: 'Rejected', variant: 'outline' };
    case 'superseded':
      return { label: 'Outdated', variant: 'outline' };
    case 'pending':
    default:
      return { label: 'Preview — Not Applied Yet', variant: 'default' };
  }
}

function formatCostDelta(
  delta: number | null | undefined,
  currency: string
): string | null {
  if (delta == null || Number.isNaN(delta)) {
    return null;
  }
  if (delta === 0) {
    return 'No net change';
  }
  const absFormatted = formatResearchMoney(Math.abs(delta), currency);
  if (!absFormatted) {
    return null;
  }
  return delta > 0 ? `+${absFormatted}` : `-${absFormatted}`;
}

function DiffItemRow({
  item,
  fallbackCurrency,
}: {
  item: ApiPreviewDiffItem;
  fallbackCurrency: string;
}) {
  const badge = changeTypeBadgeProps(item.change_type);
  const currency = item.currency ?? fallbackCurrency;
  const dayLabel =
    item.target_day_number != null && item.target_day_number !== item.day_number
      ? `Day ${item.day_number} -> Day ${item.target_day_number}`
      : `Day ${item.day_number}`;

  return (
    <div className="border-border bg-muted/30 flex flex-col gap-1.5 rounded-lg border px-3 py-2.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <Badge variant={badge.variant} className={cn('text-[10px]', badge.className)}>
            {badge.label}
          </Badge>
          <span className="text-foreground font-semibold break-words">
            {item.title}
          </span>
        </div>
        <Badge variant="outline" className="shrink-0 text-[10px]">
          {dayLabel}
        </Badge>
      </div>

      {(item.before_timing || item.after_timing) && (
        <div className="text-muted-foreground flex flex-wrap items-center gap-1.5">
          <Clock className="size-3 shrink-0" />
          {item.before_timing && (
            <span className="line-through opacity-75">{item.before_timing}</span>
          )}
          {item.before_timing && item.after_timing && (
            <ArrowRight className="size-3 shrink-0" />
          )}
          {item.after_timing && (
            <span className="text-foreground font-medium">{item.after_timing}</span>
          )}
        </div>
      )}

      {(item.before_location || item.after_location) &&
        item.before_location !== item.after_location && (
          <div className="text-muted-foreground flex flex-wrap items-center gap-1.5">
            <span>Location:</span>
            {item.before_location && (
              <span className="line-through opacity-75">{item.before_location}</span>
            )}
            {item.before_location && item.after_location && (
              <ArrowRight className="size-3 shrink-0" />
            )}
            {item.after_location && (
              <span className="text-foreground font-medium">{item.after_location}</span>
            )}
          </div>
        )}

      {(item.before_cost != null || item.after_cost != null) &&
        item.before_cost !== item.after_cost && (
          <div className="text-muted-foreground flex flex-wrap items-center gap-1.5">
            <Wallet className="size-3 shrink-0" />
            {item.before_cost != null && (
              <span className="line-through opacity-75">
                {formatResearchMoney(item.before_cost, currency)}
              </span>
            )}
            {item.before_cost != null && item.after_cost != null && (
              <ArrowRight className="size-3 shrink-0" />
            )}
            {item.after_cost != null && (
              <span className="text-foreground font-medium">
                {formatResearchMoney(item.after_cost, currency)}
              </span>
            )}
          </div>
        )}

      {item.protected_fields_preserved && item.protected_fields_preserved.length > 0 && (
        <div className="text-muted-foreground flex flex-wrap items-center gap-1 pt-0.5 text-[11px]">
          <Lock className="size-3 shrink-0" />
          <span>
            Preserved manual edits: {item.protected_fields_preserved.join(', ')}
          </span>
        </div>
      )}
    </div>
  );
}

export function ItineraryProposalCard({
  proposal,
  activeVersionNumber = null,
  isApplying = false,
  isRejecting = false,
  isRevising = false,
  onApprove,
  onReject,
  onRevise,
  onOpenItinerary,
  compact = false,
}: ItineraryProposalCardProps) {
  const [showReviseInput, setShowReviseInput] = useState(false);
  const [reviseText, setReviseText] = useState('');
  const [conflictChoices, setConflictChoices] = useState<
    Record<string, ConflictResolutionDecision>
  >({});

  const isStaleVersion =
    proposal.status === 'expired' ||
    proposal.status === 'superseded' ||
    (activeVersionNumber != null &&
      proposal.baseVersionNumber !== activeVersionNumber &&
      proposal.status === 'pending');

  const isPending = proposal.status === 'pending' && !isStaleVersion;
  const canDecide =
    proposal.status === 'pending' ||
    proposal.status === 'expired' ||
    proposal.status === 'superseded';
  const busy = isApplying || isRejecting || isRevising;
  const statusInfo = statusBadgeProps(proposal.status, isStaleVersion);

  const currency = proposal.budgetImpact?.currency || 'USD';
  const budgetDeltaLabel = formatCostDelta(proposal.budgetImpact?.delta, currency);
  const beforeTotalLabel = formatResearchMoney(
    proposal.budgetImpact?.before_total ?? null,
    currency
  );
  const afterTotalLabel = formatResearchMoney(
    proposal.budgetImpact?.after_total ?? null,
    currency
  );

  const transitDelta = proposal.travelTimeImpact?.delta_minutes ?? 0;
  const transitDeltaLabel =
    transitDelta === 0
      ? 'No change'
      : transitDelta > 0
        ? `+${transitDelta} min`
        : `${transitDelta} min`;

  const resolvedChoices: Record<string, ConflictResolutionDecision> = {};
  for (const conflict of proposal.manualConflicts) {
    for (const fc of conflict.field_conflicts ?? []) {
      resolvedChoices[fc.conflict_key] =
        conflictChoices[fc.conflict_key] ?? fc.resolution ?? 'preserve_manual';
    }
  }
  const preservedCount = Object.values(resolvedChoices).filter(
    (v) => v === 'preserve_manual'
  ).length;

  const handleSubmitRevision = async () => {
    const trimmed = reviseText.trim();
    if (!trimmed) {
      return;
    }
    await onRevise(proposal.id, trimmed);
    setReviseText('');
    setShowReviseInput(false);
  };

  return (
    <Card
      className={cn(
        'border-primary/35 w-full overflow-hidden shadow-sm',
        compact ? 'max-w-2xl' : 'max-w-3xl'
      )}
    >
      <CardHeader className="bg-primary/5 border-border gap-2 border-b pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex min-w-0 items-center gap-2 text-base">
            <Sparkles className="text-primary size-4 shrink-0" />
            <span>Proposed Itinerary Changes</span>
          </CardTitle>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant="outline" className="text-[11px]">
              Target: v{proposal.baseVersionNumber}
            </Badge>
            <Badge variant={statusInfo.variant} className="text-[11px]">
              {statusInfo.label}
            </Badge>
          </div>
        </div>

        {proposal.affectedDays.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-0.5 text-xs">
            <CalendarDays className="text-muted-foreground size-3.5 shrink-0" />
            <span className="text-muted-foreground">Affected days:</span>
            {proposal.affectedDays.map((day) => (
              <Badge key={day} variant="secondary" className="text-[10px]">
                Day {day}
              </Badge>
            ))}
          </div>
        )}
      </CardHeader>

      <CardContent className="flex flex-col gap-3.5 pt-4">
        {isStaleVersion && (
          <Alert variant="destructive">
            <AlertTriangle className="size-4" />
            <AlertTitle>Outdated proposal — itinerary updated</AlertTitle>
            <AlertDescription>
              This proposal was generated against v{proposal.baseVersionNumber}, but the
              current itinerary is now v{activeVersionNumber ?? 'newer'}. Outdated
              proposals cannot be approved—regenerate a fresh preview against the latest
              version instead.
            </AlertDescription>
          </Alert>
        )}

        {proposal.explanation && (
          <p className="text-foreground text-sm leading-relaxed">
            {proposal.explanation}
          </p>
        )}

        {proposal.manualConflicts.length > 0 && (
          <Alert>
            <Lock className="size-4" />
            <AlertTitle className="flex flex-wrap items-center gap-2">
              <span>Manual edit conflicts</span>
              {preservedCount > 0 && (
                <Badge variant="secondary" className="text-[10px]">
                  Partial application ({preservedCount} manual edit
                  {preservedCount === 1 ? '' : 's'} kept)
                </Badge>
              )}
            </AlertTitle>
            <AlertDescription className="flex flex-col gap-2.5 pt-1 text-xs">
              <p>
                Choose whether to keep your manual values (default) or allow AI
                changes per field. Non-conflicting edits will still apply.
              </p>
              {proposal.manualConflicts.map((conflict, idx) => (
                <div
                  key={`${conflict.activity_id}-${idx}`}
                  className="border-border bg-muted/30 flex flex-col gap-2 rounded-md border p-2.5"
                >
                  <div className="font-semibold">
                    Day {conflict.day_number}: {conflict.activity_title}
                  </div>
                  {conflict.field_conflicts && conflict.field_conflicts.length > 0 ? (
                    <div className="flex flex-col gap-2">
                      {conflict.field_conflicts.map((fc) => {
                        const decision =
                          resolvedChoices[fc.conflict_key] ?? 'preserve_manual';
                        return (
                          <div
                            key={fc.conflict_key}
                            className="border-border bg-background flex flex-col gap-1.5 rounded border p-2"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-medium capitalize">
                                Field: {fc.field.replace(/_/g, ' ')}
                              </span>
                              <div className="flex flex-wrap items-center gap-1">
                                <Button
                                  type="button"
                                  size="sm"
                                  variant={
                                    decision === 'preserve_manual' ? 'default' : 'outline'
                                  }
                                  disabled={busy || !isPending}
                                  onClick={() =>
                                    setConflictChoices((prev) => ({
                                      ...prev,
                                      [fc.conflict_key]: 'preserve_manual',
                                    }))
                                  }
                                  className="h-6 px-2 text-[11px]"
                                >
                                  Keep manual
                                </Button>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant={
                                    decision === 'allow_ai' ? 'default' : 'outline'
                                  }
                                  disabled={busy || !isPending}
                                  onClick={() =>
                                    setConflictChoices((prev) => ({
                                      ...prev,
                                      [fc.conflict_key]: 'allow_ai',
                                    }))
                                  }
                                  className="h-6 px-2 text-[11px]"
                                >
                                  Allow AI change
                                </Button>
                              </div>
                            </div>
                            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                              <div className="bg-muted/40 rounded px-2 py-1">
                                <span className="text-muted-foreground block text-[10px]">
                                  Your manual value
                                </span>
                                <span className="font-medium">
                                  {fc.existing_value || '—'}
                                </span>
                              </div>
                              <div className="bg-muted/40 rounded px-2 py-1">
                                <span className="text-muted-foreground block text-[10px]">
                                  AI proposed value
                                </span>
                                <span className="font-medium">
                                  {fc.proposed_value || '—'}
                                </span>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p>{conflict.message}</p>
                  )}
                </div>
              ))}
            </AlertDescription>
          </Alert>
        )}

        {(proposal.previewDiff.items.length > 0 ||
          proposal.previewDiff.day_changes.length > 0 ||
          proposal.previewDiff.metadata_changes.length > 0) && (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
                Diff preview
              </span>
              {proposal.previewDiff.has_metadata_only_changes && (
                <Badge variant="outline" className="text-[10px]">
                  Metadata-only difference (no new version on approve)
                </Badge>
              )}
            </div>

            {proposal.previewDiff.metadata_changes.map((msg, idx) => (
              <div
                key={`meta-${idx}`}
                className="border-border bg-muted/30 text-foreground rounded-md border px-3 py-2 text-xs"
              >
                {msg}
              </div>
            ))}

            {proposal.previewDiff.day_changes.map((dc) => (
              <div
                key={`day-${dc.day_number}`}
                className="border-border bg-muted/30 flex flex-col gap-1 rounded-md border px-3 py-2 text-xs"
              >
                <span className="font-semibold">Day {dc.day_number} details updated</span>
                {dc.before_title !== dc.after_title && (
                  <span className="text-muted-foreground">
                    Title: <span className="line-through">{dc.before_title}</span>{' '}
                    -&gt; <span className="text-foreground">{dc.after_title}</span>
                  </span>
                )}
              </div>
            ))}

            {proposal.previewDiff.items.map((item, idx) => (
              <DiffItemRow
                key={`${item.activity_id ?? item.title}-${idx}`}
                item={item}
                fallbackCurrency={currency}
              />
            ))}
          </div>
        )}

        <Separator />

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <div className="border-border bg-muted/20 rounded-md border p-2.5 text-xs">
            <span className="text-muted-foreground block text-[11px]">
              Estimated budget impact
            </span>
            <div className="text-foreground mt-0.5 font-semibold">
              {beforeTotalLabel && afterTotalLabel ? (
                <span>
                  {beforeTotalLabel} -&gt; {afterTotalLabel}
                </span>
              ) : (
                <span>{afterTotalLabel ?? beforeTotalLabel ?? 'Calculated on apply'}</span>
              )}
            </div>
            {budgetDeltaLabel && (
              <span className="text-muted-foreground text-[11px]">
                {budgetDeltaLabel}
              </span>
            )}
          </div>

          <div className="border-border bg-muted/20 rounded-md border p-2.5 text-xs">
            <span className="text-muted-foreground block text-[11px]">
              Travel time impact
            </span>
            <div className="text-foreground mt-0.5 font-semibold">
              {proposal.travelTimeImpact?.before_total_minutes ?? 0}m -&gt;{' '}
              {proposal.travelTimeImpact?.after_total_minutes ?? 0}m
            </div>
            <span className="text-muted-foreground text-[11px]">{transitDeltaLabel}</span>
          </div>

          <div className="border-border bg-muted/20 rounded-md border p-2.5 text-xs">
            <span className="text-muted-foreground block text-[11px]">
              Schedule feasibility
            </span>
            <div className="text-foreground mt-0.5 font-semibold">
              {proposal.validationResults?.feasibility_score_before ?? '—'}/100 -&gt;{' '}
              {proposal.validationResults?.feasibility_score_after ?? '—'}/100
            </div>
            <span className="text-muted-foreground text-[11px]">
              {proposal.validationResults?.is_valid
                ? 'Schedule valid'
                : 'Needs schedule adjustment'}
            </span>
          </div>
        </div>

        {(proposal.validationResults?.warnings?.length > 0 ||
          proposal.validationResults?.errors?.length > 0) && (
          <Alert
            variant={
              proposal.validationResults.errors.length > 0 ? 'destructive' : 'default'
            }
          >
            <ShieldAlert className="size-4" />
            <AlertTitle>Schedule notes & checks</AlertTitle>
            <AlertDescription>
              <ul className="mt-1 list-disc space-y-1 pl-4 text-xs">
                {proposal.validationResults.errors.map((err, i) => (
                  <li key={`err-${i}`}>{err}</li>
                ))}
                {proposal.validationResults.warnings.map((warn, i) => (
                  <li key={`warn-${i}`}>{warn}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}

        {showReviseInput && canDecide && (
          <div className="border-border bg-muted/20 flex flex-col gap-2 rounded-lg border p-3">
            <label
              htmlFor={`revise-feedback-${proposal.id}`}
              className="text-xs font-medium"
            >
              Tell the assistant how to adjust this proposal
            </label>
            <Textarea
              id={`revise-feedback-${proposal.id}`}
              rows={2}
              placeholder="e.g. Keep my edited lunch time and suggest an indoor afternoon option"
              value={reviseText}
              onChange={(e) => setReviseText(e.target.value)}
              disabled={busy}
            />
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => setShowReviseInput(false)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={busy || !reviseText.trim()}
                onClick={() => void handleSubmitRevision()}
              >
                {isRevising ? 'Regenerating...' : 'Generate Revised Preview'}
              </Button>
            </div>
          </div>
        )}
      </CardContent>

      {canDecide && (
        <CardFooter className="border-border bg-muted/20 flex flex-wrap items-center justify-between gap-2 border-t pt-3">
          <div className="flex flex-wrap items-center gap-2">
            {isPending && (
              <Button
                type="button"
                size="sm"
                disabled={busy}
                onClick={() =>
                  void onApprove(
                    proposal.id,
                    resolvedChoices,
                    `approve-${proposal.id}-v${proposal.baseVersionNumber}`
                  )
                }
                className="gap-1.5"
              >
                <Check className="size-3.5" />
                {isApplying ? 'Applying...' : 'Approve & Apply'}
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                if (isStaleVersion) {
                  void onRevise(
                    proposal.id,
                    'Regenerate this proposal cleanly against the latest itinerary version.'
                  );
                } else {
                  setShowReviseInput((v) => !v);
                }
              }}
              className="gap-1.5"
            >
              <MessageSquarePlus className="size-3.5" />
              {isRevising
                ? 'Regenerating...'
                : isStaleVersion
                  ? 'Regenerate against Latest Version'
                  : 'Ask AI to Revise'}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => void onReject(proposal.id)}
              className="gap-1.5"
            >
              <X className="size-3.5" />
              {isRejecting ? 'Rejecting...' : 'Reject'}
            </Button>
          </div>
          {onOpenItinerary && (
            <Button
              type="button"
              size="sm"
              variant="link"
              onClick={onOpenItinerary}
              className="h-auto p-0 text-xs"
            >
              Open Itinerary
            </Button>
          )}
        </CardFooter>
      )}
    </Card>
  );
}
