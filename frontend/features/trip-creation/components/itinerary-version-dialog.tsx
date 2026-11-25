'use client';

import { useState } from 'react';
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  GitCompare,
  History,
  RotateCcw,
} from 'lucide-react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import { mapItineraryComparisonResponse } from '@/features/trip-creation/services/itinerary-mapping';
import { formatResearchMoney } from '@/features/trip-creation/services/research-mapping';
import {
  compareItineraryVersions,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import type {
  CheckpointSourceType,
  ItineraryComparison,
  ItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';

interface ItineraryVersionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tripId: string;
  guestSessionId: string | null;
  versions: ItineraryVersionSummary[];
  activeVersionId: string | null;
  activeVersionNumber: number;
  onRestoreVersion: (sourceItineraryId: string) => Promise<void>;
}

export function sourceTypeLabel(sourceType: CheckpointSourceType): string {
  switch (sourceType) {
    case 'initial_generation':
      return 'Initial generation';
    case 'manual_save':
      return 'Manual save';
    case 'ai_approval':
      return 'AI approval';
    case 'restoration':
      return 'Restoration';
    case 'checkpoint':
    default:
      return 'Checkpoint';
  }
}

export function itineraryStatusLabel(ver: {
  isHead: boolean;
  isCurrentlyFinalized: boolean;
  status: string;
}): {
  label: string;
  variant: 'default' | 'secondary' | 'outline';
  className?: string;
} {
  if (ver.isHead && ver.isCurrentlyFinalized) {
    return {
      label: 'Finalized',
      variant: 'secondary',
      className:
        'bg-emerald-600/15 text-emerald-700 border-emerald-500/30 dark:bg-emerald-500/20 dark:text-emerald-300',
    };
  }
  if (ver.isHead) {
    return {
      label: ver.status === 'reopened' ? 'Draft (Reopened)' : 'Draft',
      variant: 'secondary',
    };
  }
  return {
    label: 'Historical',
    variant: 'outline',
    className: 'text-muted-foreground',
  };
}

function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function VersionHistoryBody({
  tripId,
  guestSessionId,
  versions,
  activeVersionId,
  activeVersionNumber,
  onRestoreVersion,
  onClose,
}: {
  tripId: string;
  guestSessionId: string | null;
  versions: ItineraryVersionSummary[];
  activeVersionId: string | null;
  activeVersionNumber: number;
  onRestoreVersion: (sourceItineraryId: string) => Promise<void>;
  onClose: () => void;
}) {
  const sortedVersions = [...versions].sort(
    (a, b) => b.versionNumber - a.versionNumber
  );
  const latest = sortedVersions[0];
  const previous = sortedVersions[1] ?? sortedVersions[0];

  const [baseId, setBaseId] = useState<string>(previous?.id ?? '');
  const [targetId, setTargetId] = useState<string>(
    activeVersionId || latest?.id || ''
  );
  const [comparison, setComparison] = useState<ItineraryComparison | null>(null);
  const [isComparing, setIsComparing] = useState(false);
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleCompare = async () => {
    if (!baseId || !targetId) return;
    setIsComparing(true);
    setError(null);
    try {
      const res = await compareItineraryVersions(
        tripId,
        guestSessionId,
        baseId,
        targetId
      );
      setComparison(mapItineraryComparisonResponse(res));
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsComparing(false);
    }
  };

  const handleRestore = async (sourceId: string) => {
    setRestoringId(sourceId);
    setError(null);
    try {
      await onRestoreVersion(sourceId);
      onClose();
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setRestoringId(null);
    }
  };

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <History className="size-4" />
          Version History
        </DialogTitle>
        <DialogDescription>
          Immutable version timeline (currently on v{activeVersionNumber}).
          Restoring an older version creates a new Draft based on v
          {activeVersionNumber} without altering history.
        </DialogDescription>
      </DialogHeader>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <div className="flex flex-col gap-2.5">
        {sortedVersions.map((ver) => {
          const statusMeta = itineraryStatusLabel(ver);
          const stats = ver.changeStats ?? {};
          const statBadges = [
            stats.added ? `+${stats.added} added` : null,
            stats.modified ? `~${stats.modified} modified` : null,
            stats.moved ? `->${stats.moved} moved` : null,
            stats.removed ? `-${stats.removed} removed` : null,
          ].filter(Boolean) as string[];

          return (
            <div
              key={ver.id}
              className="border-border bg-muted/20 flex flex-wrap items-start justify-between gap-3 rounded-lg border p-3 text-xs"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-foreground text-sm font-semibold">
                    v{ver.versionNumber}
                  </span>
                  {ver.isHead && (
                    <Badge variant="default" className="text-[10px]">
                      Current
                    </Badge>
                  )}
                  <Badge
                    variant={statusMeta.variant}
                    className={`text-[10px] ${statusMeta.className ?? ''}`}
                  >
                    {ver.isCurrentlyFinalized && (
                      <CheckCircle2 className="mr-1 size-3" />
                    )}
                    {statusMeta.label}
                  </Badge>
                  {!ver.isCurrentlyFinalized && ver.wasEverFinalized && (
                    <Badge
                      variant="outline"
                      title={
                        ver.finalizedAt
                          ? `Finalized on ${formatTimestamp(ver.finalizedAt)}`
                          : 'Previously finalized in history'
                      }
                      className="text-muted-foreground text-[10px]"
                    >
                      <Clock className="mr-1 size-2.5" />
                      Previously finalized
                    </Badge>
                  )}
                  <Badge variant="outline" className="text-[10px]">
                    {sourceTypeLabel(ver.sourceType)}
                  </Badge>
                  {ver.parentVersionNumber != null && (
                    <span className="text-muted-foreground text-[11px]">
                      parent v{ver.parentVersionNumber}
                    </span>
                  )}
                </div>
                <p className="text-foreground font-medium">{ver.title}</p>
                {ver.versionSummary && (
                  <p className="text-muted-foreground">{ver.versionSummary}</p>
                )}
                {statBadges.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {statBadges.map((pill) => (
                      <Badge
                        key={pill}
                        variant="secondary"
                        className="text-[10px] font-normal"
                      >
                        {pill}
                      </Badge>
                    ))}
                  </div>
                )}
                <div className="text-muted-foreground flex flex-wrap gap-3 pt-0.5 text-[11px]">
                  <span>{formatTimestamp(ver.createdAt)}</span>
                  <span>{ver.daysCount} days</span>
                  <span>{ver.activitiesCount} activities</span>
                  {ver.totalCost !== null && (
                    <span>
                      Est. {formatResearchMoney(ver.totalCost, ver.currency)}
                    </span>
                  )}
                </div>
              </div>
              {!ver.isHead && (
                <div className="flex flex-col items-end gap-1">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={restoringId !== null}
                    onClick={() => void handleRestore(ver.id)}
                    className="shrink-0 gap-1.5"
                  >
                    <RotateCcw className="size-3.5" />
                    {restoringId === ver.id
                      ? 'Restoring...'
                      : 'Restore as New Draft'}
                  </Button>
                  <span className="text-muted-foreground text-[10px]">
                    New checkpoint · parent v{activeVersionNumber}
                  </span>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {sortedVersions.length >= 2 && (
        <>
          <Separator />
          <div className="flex flex-col gap-3">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <GitCompare className="size-4" />
              <span>Compare checkpoints</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Base version"
                value={baseId}
                onChange={(e) => setBaseId(e.target.value)}
                className="border-input bg-background text-foreground rounded-md border px-2.5 py-1.5 text-xs"
              >
                {sortedVersions.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.versionNumber} ({v.isHead ? 'Current' : 'Historical'})
                  </option>
                ))}
              </select>
              <ArrowRight className="text-muted-foreground size-4 shrink-0" />
              <select
                aria-label="Target version"
                value={targetId}
                onChange={(e) => setTargetId(e.target.value)}
                className="border-input bg-background text-foreground rounded-md border px-2.5 py-1.5 text-xs"
              >
                {sortedVersions.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.versionNumber} ({v.isHead ? 'Current' : 'Historical'})
                  </option>
                ))}
              </select>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                disabled={isComparing || !baseId || !targetId}
                onClick={() => void handleCompare()}
              >
                {isComparing ? <Spinner className="size-3.5" /> : 'Compare'}
              </Button>
            </div>

            {comparison && (
              <div className="border-border bg-muted/20 flex flex-col gap-2 rounded-lg border p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 font-medium">
                  <span>
                    v{comparison.baseVersion.versionNumber} -&gt; v
                    {comparison.targetVersion.versionNumber}
                  </span>
                  <div className="flex flex-wrap gap-2">
                    <Badge variant="outline" className="text-[10px]">
                      {comparison.diff.content_changed === false
                        ? 'Metadata-only / identical content'
                        : 'Meaningful content changes'}
                    </Badge>
                    {comparison.budgetImpact.delta != null && (
                      <span>
                        Budget diff:{' '}
                        {comparison.budgetImpact.delta >= 0 ? '+' : ''}
                        {formatResearchMoney(
                          comparison.budgetImpact.delta,
                          comparison.budgetImpact.currency
                        )}
                      </span>
                    )}
                    {comparison.travelTimeImpact.delta_minutes !== 0 && (
                      <span>
                        Transit:{' '}
                        {comparison.travelTimeImpact.delta_minutes > 0 ? '+' : ''}
                        {comparison.travelTimeImpact.delta_minutes}m
                      </span>
                    )}
                  </div>
                </div>
                {comparison.diff.items.length === 0 &&
                comparison.diff.day_changes.length === 0 &&
                comparison.diff.metadata_changes.length === 0 ? (
                  <p className="text-muted-foreground">
                    No structural activity or day differences between these checkpoints.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {comparison.diff.metadata_changes.map((m, idx) => (
                      <li
                        key={`meta-${idx}`}
                        className="border-border bg-background rounded border px-2.5 py-1.5"
                      >
                        {m}
                      </li>
                    ))}
                    {comparison.diff.day_changes.map((dc) => (
                      <li
                        key={`dc-${dc.day_number}`}
                        className="border-border bg-background rounded border px-2.5 py-1.5"
                      >
                        <strong>DAY {dc.day_number} UPDATED:</strong>{' '}
                        {dc.before_title} -&gt; {dc.after_title}
                      </li>
                    ))}
                    {comparison.diff.items.map((item, idx) => (
                      <li
                        key={`${item.activity_id ?? item.title}-${idx}`}
                        className="border-border bg-background flex flex-col gap-1 rounded border px-2.5 py-1.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span>
                            <strong className="uppercase">{item.change_type}</strong>{' '}
                            {item.title}
                          </span>
                          <span className="text-muted-foreground">
                            Day {item.day_number}
                            {item.target_day_number
                              ? ` -> Day ${item.target_day_number}`
                              : ''}
                          </span>
                        </div>
                        {(item.before_timing || item.after_timing) && (
                          <span className="text-muted-foreground text-[11px]">
                            Timing: {item.before_timing || '—'} -&gt;{' '}
                            {item.after_timing || '—'}
                          </span>
                        )}
                        {item.before_cost !== item.after_cost && (
                          <span className="text-muted-foreground text-[11px]">
                            Cost:{' '}
                            {item.before_cost != null ? item.before_cost : '—'} -&gt;{' '}
                            {item.after_cost != null ? item.after_cost : '—'}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        </>
      )}

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Close
        </Button>
      </DialogFooter>
    </>
  );
}

export function ItineraryVersionDialog({
  open,
  onOpenChange,
  tripId,
  guestSessionId,
  versions,
  activeVersionId,
  activeVersionNumber,
  onRestoreVersion,
}: ItineraryVersionDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
        {open && (
          <VersionHistoryBody
            key={`${activeVersionId ?? 'none'}-${versions.length}`}
            tripId={tripId}
            guestSessionId={guestSessionId}
            versions={versions}
            activeVersionId={activeVersionId}
            activeVersionNumber={activeVersionNumber}
            onRestoreVersion={onRestoreVersion}
            onClose={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
