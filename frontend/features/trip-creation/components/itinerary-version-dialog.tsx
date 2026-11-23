'use client';

import { useState } from 'react';
import {
  ArrowRight,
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
  ItineraryComparison,
  ItineraryStatus,
  ItineraryVersionSummary,
} from '@/features/trip-creation/types/itinerary';

interface ItineraryVersionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tripId: string;
  guestSessionId: string;
  versions: ItineraryVersionSummary[];
  activeVersionId: string | null;
  onRestoreVersion: (sourceItineraryId: string) => Promise<void>;
}

export function itineraryStatusLabel(status: ItineraryStatus): {
  label: string;
  variant: 'default' | 'secondary' | 'outline';
} {
  switch (status) {
    case 'finalized':
      return { label: 'Finalized', variant: 'default' };
    case 'reopened':
      return { label: 'Reopened Draft', variant: 'secondary' };
    case 'archived':
      return { label: 'Historical', variant: 'outline' };
    case 'published':
      return { label: 'Published', variant: 'secondary' };
    case 'draft':
    default:
      return { label: 'Draft', variant: 'outline' };
  }
}

function VersionHistoryBody({
  tripId,
  guestSessionId,
  versions,
  activeVersionId,
  onRestoreVersion,
  onClose,
}: {
  tripId: string;
  guestSessionId: string;
  versions: ItineraryVersionSummary[];
  activeVersionId: string | null;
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
          Itinerary Version History
        </DialogTitle>
        <DialogDescription>
          Every checkpoint, approved AI change, and restored version is preserved.
          Restoring creates a new active major version without overwriting newer history.
        </DialogDescription>
      </DialogHeader>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <div className="flex flex-col gap-2.5">
        {sortedVersions.map((ver) => {
          const statusMeta = itineraryStatusLabel(ver.status);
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
                  <Badge variant={statusMeta.variant} className="text-[10px]">
                    {statusMeta.label}
                  </Badge>
                  {ver.isActive && (
                    <Badge variant="secondary" className="text-[10px]">
                      Active
                    </Badge>
                  )}
                  {ver.parentVersionNumber != null && (
                    <span className="text-muted-foreground text-[11px]">
                      from v{ver.parentVersionNumber}
                    </span>
                  )}
                </div>
                <p className="text-foreground font-medium">{ver.title}</p>
                {ver.versionSummary && (
                  <p className="text-muted-foreground">{ver.versionSummary}</p>
                )}
                <div className="text-muted-foreground flex flex-wrap gap-3 pt-0.5 text-[11px]">
                  <span>{ver.daysCount} days</span>
                  <span>{ver.activitiesCount} activities</span>
                  {ver.totalCost !== null && (
                    <span>
                      Est. {formatResearchMoney(ver.totalCost, ver.currency)}
                    </span>
                  )}
                </div>
              </div>
              {!ver.isActive && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={restoringId !== null}
                  onClick={() => void handleRestore(ver.id)}
                  className="shrink-0 gap-1.5"
                >
                  <RotateCcw className="size-3.5" />
                  {restoringId === ver.id ? 'Restoring...' : 'Restore as New Version'}
                </Button>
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
              <span>Compare versions</span>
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
                    v{v.versionNumber} ({v.isActive ? 'Active' : v.status})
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
                    v{v.versionNumber} ({v.isActive ? 'Active' : v.status})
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
                <div className="flex flex-wrap justify-between gap-2 font-medium">
                  <span>
                    Comparing v{comparison.baseVersion.versionNumber} -&gt; v
                    {comparison.targetVersion.versionNumber}
                  </span>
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
                </div>
                {comparison.diff.items.length === 0 &&
                comparison.diff.day_changes.length === 0 ? (
                  <p className="text-muted-foreground">
                    No structural activity or day differences between these versions.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {comparison.diff.items.map((item, idx) => (
                      <li
                        key={`${item.activity_id ?? item.title}-${idx}`}
                        className="border-border bg-background flex flex-wrap items-center justify-between gap-2 rounded border px-2.5 py-1.5"
                      >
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
            onRestoreVersion={onRestoreVersion}
            onClose={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
