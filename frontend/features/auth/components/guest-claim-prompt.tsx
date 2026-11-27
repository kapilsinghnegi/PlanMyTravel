'use client';

import { useCallback, useEffect, useState } from 'react';
import { ArrowRight, CheckCircle2, MapPin, Sparkles, X } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Spinner } from '@/components/ui/spinner';
import {
  claimGuestTrips,
  clearGuestSessionId,
  clearStoredTripId,
  getGuestSessionStatus,
  getStoredGuestSessionId,
  previewGuestTripsForClaim,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import {
  buildCacheOwnerKey,
  clearGuestSessionCaches,
  invalidateTripListCache,
} from '@/features/trip-creation/services/trip-cache';
import type { ApiGuestTripsPreviewResponse } from '@/features/trip-creation/types';
import { notify } from '@/lib/notifications';

const CLAIM_DISMISS_PREFIX = 'planmytravel:guest-claim-dismissed:';

function dismissalKey(userId: string, guestSessionId: string): string {
  return `${CLAIM_DISMISS_PREFIX}${userId}:${guestSessionId}`;
}

function isDismissedForSession(
  userId: string,
  guestSessionId: string
): boolean {
  if (typeof sessionStorage === 'undefined') return false;
  return sessionStorage.getItem(dismissalKey(userId, guestSessionId)) === '1';
}

function markDismissedForSession(
  userId: string,
  guestSessionId: string
): void {
  if (typeof sessionStorage === 'undefined') return;
  sessionStorage.setItem(dismissalKey(userId, guestSessionId), '1');
}

export interface GuestClaimPromptProps {
  userId: string;
  variant?: 'banner' | 'dialog';
  onClaimCompleted?: (
    claimedCount: number,
    claimedTripIds: string[]
  ) => void | Promise<void>;
}

export function GuestClaimPrompt({
  userId,
  variant = 'banner',
  onClaimCompleted,
}: GuestClaimPromptProps) {
  const [guestSessionId, setGuestSessionId] = useState<string | null>(null);
  const [preview, setPreview] = useState<ApiGuestTripsPreviewResponse | null>(
    null
  );
  const [dismissed, setDismissed] = useState(false);
  const [isClaiming, setIsClaiming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    const loadPreview = async () => {
      await Promise.resolve();
      if (cancelled) return;
      if (!userId) {
        setGuestSessionId(null);
        setPreview(null);
        return;
      }

      let storedGuestId = getStoredGuestSessionId();
      if (!storedGuestId) {
        const status = await getGuestSessionStatus();
        if (cancelled) return;
        storedGuestId = status.active ? status.guest_session_id : null;
      }
      if (!storedGuestId) {
        setGuestSessionId(null);
        setPreview(null);
        return;
      }
      if (isDismissedForSession(userId, storedGuestId)) {
        setDismissed(true);
        setGuestSessionId(storedGuestId);
        setPreview(null);
        return;
      }

      setDismissed(false);
      setGuestSessionId(storedGuestId);
      setError(null);

      try {
        const res = await previewGuestTripsForClaim(storedGuestId);
        if (cancelled) return;
        if (res.claimable_count > 0 && res.trips.length > 0) {
          setPreview(res);
        } else {
          setPreview(null);
        }
      } catch {
        if (!cancelled) {
          setPreview(null);
        }
      }
    };

    void loadPreview();
    return () => {
      cancelled = true;
    };
  }, [userId]);

  const handleSkip = useCallback(() => {
    if (userId && guestSessionId) {
      markDismissedForSession(userId, guestSessionId);
    }
    setDismissed(true);
  }, [guestSessionId, userId]);

  const handleClaim = useCallback(async () => {
    if (!guestSessionId || isClaiming) return;
    setIsClaiming(true);
    setError(null);
    try {
      const result = await claimGuestTrips(guestSessionId);
      clearGuestSessionCaches(guestSessionId);
      clearGuestSessionId();
      clearStoredTripId();
      invalidateTripListCache(buildCacheOwnerKey({ userId }));
      setPreview(null);

      const transferred =
        result.claimed_count > 0
          ? result.claimed_count
          : result.already_claimed_or_unavailable;
      if (transferred > 0) {
        notify.success({
          title: `Claimed ${transferred} ${
            transferred === 1 ? 'trip' : 'trips'
          } into your account`,
          description:
            result.claimed_count > 0
              ? 'Your previous guest plans are now saved to your account.'
              : 'These trips were already linked to your account.',
          dedupeKey: `guest-claim:${guestSessionId}`,
        });
      }

      if (onClaimCompleted) {
        await onClaimCompleted(result.claimed_count, result.claimed_trip_ids);
      }
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setIsClaiming(false);
    }
  }, [guestSessionId, isClaiming, onClaimCompleted, userId]);

  if (dismissed || !preview || preview.claimable_count === 0) {
    return null;
  }

  const tripCountLabel = `${preview.claimable_count} ${
    preview.claimable_count === 1 ? 'guest trip' : 'guest trips'
  }`;

  if (variant === 'dialog') {
    return (
      <Dialog
        open
        onOpenChange={(open) => {
          if (!open && !isClaiming) handleSkip();
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Sparkles className="text-accent size-4" />
              Save your guest trips to this account
            </DialogTitle>
            <DialogDescription>
              We found {tripCountLabel} created in this browser session. Transfer
              ownership so they stay synced across devices.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-2.5">
            <ul className="border-border bg-muted/40 max-h-48 space-y-2 overflow-y-auto rounded-lg border p-3">
              {preview.trips.map((trip) => (
                <li
                  key={trip.id}
                  className="flex items-center justify-between gap-2 text-sm"
                >
                  <span className="flex min-w-0 items-center gap-2 font-medium">
                    <MapPin className="text-muted-foreground size-3.5 shrink-0" />
                    <span className="truncate">{trip.display_name}</span>
                  </span>
                  {trip.destination && (
                    <Badge variant="secondary" className="shrink-0 text-xs">
                      {trip.destination}
                    </Badge>
                  )}
                </li>
              ))}
            </ul>

            {error && (
              <Alert variant="destructive">
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
          </div>

          <DialogFooter className="gap-2 sm:justify-between">
            <Button
              type="button"
              variant="ghost"
              disabled={isClaiming}
              onClick={handleSkip}
            >
              Skip for now
            </Button>
            <Button
              type="button"
              disabled={isClaiming}
              onClick={handleClaim}
            >
              {isClaiming ? (
                <>
                  <Spinner className="size-4" />
                  Claiming trips…
                </>
              ) : (
                <>
                  <CheckCircle2 className="size-4" />
                  Claim {tripCountLabel}
                </>
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    );
  }

  return (
    <Card className="border-accent/35 bg-accent/5">
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-1">
            <CardTitle className="flex items-center gap-2 text-base">
              <Sparkles className="text-accent size-4 shrink-0" />
              Save your {tripCountLabel} to your account
            </CardTitle>
            <CardDescription>
              We found trips planned earlier in this browser as a guest. Claim
              them now so only your account can access and keep them.
            </CardDescription>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Dismiss guest trip claim prompt"
            disabled={isClaiming}
            onClick={handleSkip}
          >
            <X className="size-4" />
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 pt-0">
        <div className="flex flex-wrap gap-2">
          {preview.trips.slice(0, 5).map((trip) => (
            <Badge
              key={trip.id}
              variant="secondary"
              className="gap-1.5 py-1 font-normal"
            >
              <MapPin className="size-3" />
              <span>{trip.display_name}</span>
            </Badge>
          ))}
          {preview.trips.length > 5 && (
            <Badge variant="outline" className="py-1 font-normal">
              +{preview.trips.length - 5} more
            </Badge>
          )}
        </div>

        {error && (
          <Alert variant="destructive">
            <AlertTitle>Could not claim guest trips</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </CardContent>

      <CardFooter className="flex flex-wrap items-center gap-2 pt-0">
        <Button type="button" disabled={isClaiming} onClick={handleClaim}>
          {isClaiming ? (
            <>
              <Spinner className="size-4" />
              Claiming…
            </>
          ) : (
            <>
              Claim trips to my account
              <ArrowRight className="size-4" />
            </>
          )}
        </Button>
        <Button
          type="button"
          variant="ghost"
          disabled={isClaiming}
          onClick={handleSkip}
        >
          Skip for now
        </Button>
      </CardFooter>
    </Card>
  );
}
