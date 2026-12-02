'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Compass } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import {
  createTrip,
  getStoredGuestSessionId,
  storeGuestSessionId,
  storeTripId,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import {
  buildCacheOwnerKey,
  invalidateTripListCache,
  setCachedTripWorkspace,
} from '@/features/trip-creation/services/trip-cache';
import {
  workspaceHref,
  workspaceViewFromSearch,
} from '@/features/trip-creation/types';
import { authClient } from '@/lib/auth/client';

const INITIAL_PROMPT_STORAGE_KEY = 'planmytravel:initial-prompt';
const PENDING_PROMPT_STORAGE_PREFIX = 'planmytravel:pending-prompt:';

export default function TripNewPage() {
  const router = useRouter();
  const startedRef = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const { data: sessionData, isPending: isSessionPending } =
    authClient.useSession();
  const sessionUserId = sessionData?.user?.id ?? null;

  const provisionTrip = useCallback(
    async (resolvedUserId: string | null) => {
      setError(null);
      const initialPrompt =
        typeof sessionStorage !== 'undefined'
          ? sessionStorage.getItem(INITIAL_PROMPT_STORAGE_KEY)
          : null;
      const requestedView =
        typeof window !== 'undefined'
          ? workspaceViewFromSearch(window.location.search)
          : 'overview';

      try {
        const existingSession = resolvedUserId
          ? null
          : getStoredGuestSessionId();
        const created = await createTrip(existingSession);
        const guestSessionId = created.trip.guest_session_id;
        if (!resolvedUserId && guestSessionId) {
          storeGuestSessionId(guestSessionId);
        }
        storeTripId(created.trip.id);

        const ownerKey = buildCacheOwnerKey({
          userId: resolvedUserId,
          guestSessionId,
        });
        if (ownerKey) {
          setCachedTripWorkspace(ownerKey, created.trip.id, {
            tripState: {
              trip: created.trip,
              messages: created.messages,
              next_question: created.next_question,
              ai_notice: null,
              active_proposal: null,
            },
          });
          invalidateTripListCache(ownerKey);
        }

        if (initialPrompt && typeof sessionStorage !== 'undefined') {
          sessionStorage.removeItem(INITIAL_PROMPT_STORAGE_KEY);
          sessionStorage.setItem(
            `${PENDING_PROMPT_STORAGE_PREFIX}${created.trip.id}`,
            initialPrompt
          );
        }

        router.replace(workspaceHref(requestedView, created.trip.id));
      } catch (err) {
        setError(userFacingApiError(err));
      }
    },
    [router]
  );

  useEffect(() => {
    if (isSessionPending || startedRef.current) return;
    startedRef.current = true;
    void provisionTrip(sessionUserId);
  }, [isSessionPending, provisionTrip, sessionUserId]);

  return (
    <div className="bg-background flex min-h-dvh flex-col items-center justify-center p-6">
      <div className="border-border bg-card w-full max-w-md space-y-5 rounded-2xl border p-6 text-center shadow-sm">
        <div className="bg-accent mx-auto flex size-11 items-center justify-center rounded-full text-white">
          <Compass size={22} />
        </div>
        {error ? (
          <>
            <div className="space-y-1.5">
              <h1 className="text-lg font-semibold">
                Could not start a new trip
              </h1>
              <p className="text-muted-foreground text-sm">{error}</p>
            </div>
            <div className="flex flex-wrap justify-center gap-2">
              <Link
                href="/my-trips"
                className="border-border hover:bg-muted inline-flex h-9 items-center justify-center rounded-xl border px-4 text-sm font-medium"
              >
                My Trips
              </Link>
              <Button
                type="button"
                size="sm"
                onClick={() => {
                  void provisionTrip(sessionUserId);
                }}
              >
                Try again
              </Button>
            </div>
          </>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-center gap-2">
              <Spinner className="size-4" />
              <h1 className="text-base font-semibold">
                Setting up your new trip workspace...
              </h1>
            </div>
            <p className="text-muted-foreground text-xs">
              Each trip has its own assistant, research, attractions, itinerary,
              and budget.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
