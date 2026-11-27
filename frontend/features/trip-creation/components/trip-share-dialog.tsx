'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Check,
  Clock,
  Copy,
  Link2,
  Lock,
  Plus,
  Share2,
  Trash2,
} from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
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
import { Input } from '@/components/ui/input';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import {
  createTripShareLink,
  listTripShareLinks,
  revokeTripShareLink,
  userFacingApiError,
} from '@/features/trip-creation/services/trip-api';
import type { ApiShareLink } from '@/features/trip-creation/types/api';
import { notify } from '@/lib/notifications';

interface TripShareDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tripId: string;
  tripName: string;
  isAuthenticated: boolean;
}

const EXPIRY_OPTIONS: Array<{ label: string; hours: number | null }> = [
  { label: 'Never expires', hours: null },
  { label: '24 hours', hours: 24 },
  { label: '7 days', hours: 24 * 7 },
  { label: '30 days', hours: 24 * 30 },
];

function formatDateTime(raw: string | null): string {
  if (!raw) return 'Never';
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

function statusBadgeVariant(
  status: ApiShareLink['status']
): 'default' | 'secondary' | 'outline' | 'destructive' {
  if (status === 'active') return 'default';
  if (status === 'revoked') return 'destructive';
  return 'secondary';
}

export function TripShareDialog({
  open,
  onOpenChange,
  tripId,
  tripName,
  isAuthenticated,
}: TripShareDialogProps) {
  const [links, setLinks] = useState<ApiShareLink[]>([]);
  const [loadingLinks, setLoadingLinks] = useState(false);
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [label, setLabel] = useState('');
  const [expiresInHours, setExpiresInHours] = useState<number | null>(24 * 7);
  const [latestShareUrl, setLatestShareUrl] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleDialogOpenChange = useCallback(
    (nextOpen: boolean) => {
      if (!nextOpen) {
        setCopied(false);
      }
      onOpenChange(nextOpen);
    },
    [onOpenChange]
  );

  useEffect(() => {
    if (!open || !isAuthenticated || !tripId) {
      return;
    }
    let cancelled = false;
    void listTripShareLinks(tripId)
      .then((res) => {
        if (!cancelled) {
          setLinks(res.links);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(userFacingApiError(err));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingLinks(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, isAuthenticated, tripId]);

  const handleCreate = async () => {
    if (!isAuthenticated || creating) return;
    setCreating(true);
    setError(null);
    setCopied(false);
    try {
      const created = await createTripShareLink(tripId, {
        label: label.trim() || null,
        expires_in_hours: expiresInHours,
      });
      const origin =
        typeof window !== 'undefined' ? window.location.origin : '';
      const resolvedUrl = origin
        ? `${origin}/shared/${created.share_token}`
        : created.share_url;
      setLatestShareUrl(resolvedUrl);
      setLabel('');
      setLinks((prev) => [created, ...prev]);
      notify.success({
        title: 'Share link created',
        description: 'Copy the link now — full tokens cannot be viewed later.',
      });
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setCreating(false);
    }
  };

  const handleCopy = async () => {
    if (!latestShareUrl) return;
    try {
      await navigator.clipboard.writeText(latestShareUrl);
      setCopied(true);
      notify.success({
        title: 'Link copied',
        description: 'Anyone with this link can view a read-only snapshot.',
      });
    } catch {
      setError('Could not copy automatically. Please copy the link manually.');
    }
  };

  const handleRevoke = async (shareId: string) => {
    if (!isAuthenticated || revokingId) return;
    setRevokingId(shareId);
    setError(null);
    try {
      const updated = await revokeTripShareLink(tripId, shareId);
      setLinks((prev) =>
        prev.map((item) => (item.id === shareId ? updated : item))
      );
      notify.success({
        title: 'Share link revoked',
        description: 'This link can no longer be used to view your trip.',
      });
    } catch (err) {
      setError(userFacingApiError(err));
    } finally {
      setRevokingId(null);
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleDialogOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Share2 className="text-accent size-4" />
            Share Trip (Read-Only)
          </DialogTitle>
          <DialogDescription>
            Create revocable read-only links for{' '}
            <span className="text-foreground font-medium">{tripName}</span>.
            Viewers never see your account details, assistant chat, or private
            settings.
          </DialogDescription>
        </DialogHeader>

        {!isAuthenticated ? (
          <Alert>
            <Lock className="size-4" />
            <AlertTitle>Sign in required to share trips</AlertTitle>
            <AlertDescription className="space-y-3 text-xs">
              <p>
                Guest trips cannot create public sharing links. Sign in or
                create a free account to claim your trip and manage revocable
                share links.
              </p>
              <Link
                href={`/login?next=${encodeURIComponent(`/trips/${tripId}/assistant`)}`}
                className="bg-primary text-primary-foreground hover:bg-primary/90 inline-flex h-8 items-center justify-center rounded-lg px-3 text-xs font-medium"
              >
                Sign in to share
              </Link>
            </AlertDescription>
          </Alert>
        ) : (
          <div className="space-y-4">
            {error && (
              <Alert variant="destructive">
                <AlertTitle>Sharing action failed</AlertTitle>
                <AlertDescription className="text-xs">{error}</AlertDescription>
              </Alert>
            )}

            <div className="border-border bg-muted/30 space-y-3 rounded-xl border p-3.5">
              <div className="space-y-1.5">
                <label
                  htmlFor="share-link-label"
                  className="text-xs font-medium"
                >
                  Link label (optional)
                </label>
                <Input
                  id="share-link-label"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder="e.g. Family & travel group"
                  maxLength={120}
                />
              </div>

              <div className="space-y-1.5">
                <span className="flex items-center gap-1 text-xs font-medium">
                  <Clock className="size-3.5" />
                  Expiration
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {EXPIRY_OPTIONS.map((opt) => (
                    <Button
                      key={opt.label}
                      type="button"
                      size="sm"
                      variant={
                        expiresInHours === opt.hours ? 'default' : 'outline'
                      }
                      onClick={() => setExpiresInHours(opt.hours)}
                      className="h-7 px-2.5 text-xs"
                    >
                      {opt.label}
                    </Button>
                  ))}
                </div>
              </div>

              <Button
                type="button"
                size="sm"
                disabled={creating}
                onClick={() => void handleCreate()}
                className="w-full gap-1.5"
              >
                {creating ? (
                  <>
                    <Spinner />
                    Creating share link...
                  </>
                ) : (
                  <>
                    <Plus className="size-3.5" />
                    Create read-only share link
                  </>
                )}
              </Button>
            </div>

            {latestShareUrl && (
              <Alert>
                <Link2 className="size-4" />
                <AlertTitle className="text-xs font-semibold">
                  New link ready — copy it now
                </AlertTitle>
                <AlertDescription className="mt-1.5 space-y-2">
                  <p className="text-muted-foreground text-xs">
                    For security, we only store a cryptographic hash. This URL
                    won&apos;t be displayed again after closing.
                  </p>
                  <div className="flex items-center gap-2">
                    <Input
                      readOnly
                      value={latestShareUrl}
                      aria-label="Generated share link"
                      className="h-8 text-xs"
                    />
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => void handleCopy()}
                      className="h-8 shrink-0 gap-1"
                    >
                      {copied ? (
                        <>
                          <Check className="size-3.5" />
                          Copied
                        </>
                      ) : (
                        <>
                          <Copy className="size-3.5" />
                          Copy
                        </>
                      )}
                    </Button>
                  </div>
                </AlertDescription>
              </Alert>
            )}

            <Separator />

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold tracking-wider uppercase">
                  Existing links ({links.length})
                </p>
                {loadingLinks && <Spinner />}
              </div>

              {!loadingLinks && links.length === 0 ? (
                <p className="text-muted-foreground py-3 text-center text-xs">
                  No sharing links have been created for this trip yet.
                </p>
              ) : (
                <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
                  {links.map((item) => (
                    <div
                      key={item.id}
                      className="border-border flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-xs"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate font-medium">
                            {item.label || 'Shared link'}
                          </span>
                          <Badge
                            variant={statusBadgeVariant(item.status)}
                            className="h-4 px-1.5 text-[10px] capitalize"
                          >
                            {item.status}
                          </Badge>
                        </div>
                        <p className="text-muted-foreground text-[11px]">
                          Created {formatDateTime(item.created_at)} ·{' '}
                          {item.expires_at
                            ? `Expires ${formatDateTime(item.expires_at)}`
                            : 'Never expires'}{' '}
                          · {item.access_count} view
                          {item.access_count === 1 ? '' : 's'}
                        </p>
                      </div>
                      {item.status === 'active' && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={revokingId === item.id}
                          onClick={() => void handleRevoke(item.id)}
                          aria-label={`Revoke ${item.label || 'shared link'}`}
                          className="text-destructive hover:text-destructive h-7 shrink-0 gap-1 px-2 text-xs"
                        >
                          <Trash2 className="size-3" />
                          {revokingId === item.id ? 'Revoking...' : 'Revoke'}
                        </Button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        <DialogFooter showCloseButton />
      </DialogContent>
    </Dialog>
  );
}
