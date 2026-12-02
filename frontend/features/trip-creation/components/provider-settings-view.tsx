'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Compass,
  ExternalLink,
  LogIn,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardAction,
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
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import { toast } from '@/components/ui/toast';
import { PasswordField } from '@/features/auth/components/auth-shell';
import {
  deleteProviderKey,
  getProviderSettings,
  saveProviderKey,
  TripApiError,
  userFacingApiError,
  validateProviderKey,
} from '@/features/trip-creation/services/trip-api';
import type {
  ApiProviderMetadata,
  ApiProviderName,
  ApiProviderValidationResponse,
} from '@/features/trip-creation/types/api';
import { authClient } from '@/lib/auth/client';
import { useRouter } from 'next/navigation';

const PROVIDER_HELP: Record<
  ApiProviderName,
  {
    placeholder: string;
    docsLabel: string;
    docsUrl: string;
    hint: string;
  }
> = {
  groq: {
    placeholder: 'gsk_••••••••••••••••••••••••',
    docsLabel: 'Groq Console',
    docsUrl: 'https://console.groq.com/keys',
    hint: 'Powers conversational planning, research synthesis, and itinerary editing.',
  },
  tavily: {
    placeholder: 'tvly-••••••••••••••••••••••••',
    docsLabel: 'Tavily Dashboard',
    docsUrl: 'https://app.tavily.com/home',
    hint: 'Powers live destination discovery, accommodation pricing, and web citations.',
  },
};

function formatDateTime(value: string | null): string | null {
  if (!value) {
    return null;
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

function sourceBadge(item: ApiProviderMetadata) {
  if (item.credential_source === 'user') {
    return <Badge variant="default">Using your key</Badge>;
  }
  if (item.credential_source === 'admin') {
    return <Badge variant="secondary">Platform fallback active</Badge>;
  }
  return <Badge variant="destructive">Not configured</Badge>;
}

function statusBadge(status: string | null) {
  if (!status) {
    return null;
  }
  switch (status) {
    case 'active':
      return <Badge variant="secondary">Verified</Badge>;
    case 'invalid':
      return <Badge variant="destructive">Invalid key</Badge>;
    case 'quota_exceeded':
      return <Badge variant="destructive">Quota exceeded</Badge>;
    case 'rate_limited':
      return <Badge variant="outline">Rate limited</Badge>;
    default:
      return <Badge variant="outline">Unverified</Badge>;
  }
}

export function ProviderSettingsView() {
  const router = useRouter();

  const { data: sessionData, isPending: isSessionPending } =
    authClient.useSession();
  const isAuthenticated = Boolean(sessionData?.user?.id);

  const [providers, setProviders] = useState<ApiProviderMetadata[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [draftKeys, setDraftKeys] = useState<Record<ApiProviderName, string>>({
    groq: '',
    tavily: '',
  });
  const [savingProvider, setSavingProvider] = useState<ApiProviderName | null>(
    null
  );
  const [validatingProvider, setValidatingProvider] =
    useState<ApiProviderName | null>(null);
  const [deletingProvider, setDeletingProvider] =
    useState<ApiProviderName | null>(null);
  const [confirmDeleteItem, setConfirmDeleteItem] =
    useState<ApiProviderMetadata | null>(null);

  const [cardFeedback, setCardFeedback] = useState<
    Partial<
      Record<
        ApiProviderName,
        { type: 'success' | 'error'; message: string; timestamp?: string }
      >
    >
  >({});

  const loadSettings = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      const response = await getProviderSettings(signal);
      if (signal?.aborted) {
        return;
      }
      setProviders(response.providers);
    } catch (error) {
      if (
        signal?.aborted ||
        (error instanceof TripApiError && error.code === 'aborted') ||
        (error as Error)?.name === 'AbortError'
      ) {
        return;
      }
      setLoadError(userFacingApiError(error));
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (isSessionPending || !isAuthenticated) {
      return;
    }
    const controller = new AbortController();
    void loadSettings(controller.signal);
    return () => controller.abort();
  }, [isAuthenticated, isSessionPending, loadSettings]);

  const handleSave = async (provider: ApiProviderName) => {
    const rawKey = draftKeys[provider].trim();
    if (rawKey.length < 8) {
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'error',
          message: 'Enter a valid API key before saving.',
        },
      }));
      return;
    }

    setSavingProvider(provider);
    setCardFeedback((prev) => ({ ...prev, [provider]: undefined }));
    try {
      const updated = await saveProviderKey(provider, {
        api_key: rawKey,
        verify: true,
      });
      setProviders((prev) =>
        prev.map((item) => (item.provider === provider ? updated : item))
      );
      setDraftKeys((prev) => ({ ...prev, [provider]: '' }));
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'success',
          message: `${updated.display_name} key verified and encrypted.`,
        },
      }));
      toast.add({
        type: 'success',
        title: `${updated.display_name} key saved`,
        description: 'Your personal API key is now active for your trips.',
      });
    } catch (error) {
      const message = userFacingApiError(error);
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'error',
          message,
        },
      }));
    } finally {
      setSavingProvider(null);
    }
  };

  const handleValidate = async (item: ApiProviderMetadata) => {
    const provider = item.provider;
    const draft = draftKeys[provider].trim();
    if (!draft && !item.configured) {
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'error',
          message: 'Enter an API key or save one first before validating.',
        },
      }));
      return;
    }

    setValidatingProvider(provider);
    setCardFeedback((prev) => ({ ...prev, [provider]: undefined }));
    try {
      const result: ApiProviderValidationResponse = await validateProviderKey(
        provider,
        draft ? { api_key: draft } : undefined
      );
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: result.valid ? 'success' : 'error',
          message: result.message,
          timestamp: formatDateTime(result.validated_at) ?? undefined,
        },
      }));
      if (!draft) {
        await loadSettings();
      }
    } catch (error) {
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'error',
          message: userFacingApiError(error),
        },
      }));
    } finally {
      setValidatingProvider(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDeleteItem) {
      return;
    }
    const provider = confirmDeleteItem.provider;
    setDeletingProvider(provider);
    setCardFeedback((prev) => ({ ...prev, [provider]: undefined }));
    try {
      const res = await deleteProviderKey(provider);
      setConfirmDeleteItem(null);
      setDraftKeys((prev) => ({ ...prev, [provider]: '' }));
      await loadSettings();
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'success',
          message: res.admin_fallback_available
            ? 'Your personal key was removed. Platform fallback credentials are active.'
            : 'Your personal key was removed. Add a new key anytime to re-enable this provider.',
        },
      }));
      toast.add({
        type: 'info',
        title: 'API key removed',
        description: res.admin_fallback_available
          ? 'Platform fallback credentials will be used.'
          : 'No fallback key is configured on the server.',
      });
    } catch (error) {
      setCardFeedback((prev) => ({
        ...prev,
        [provider]: {
          type: 'error',
          message: userFacingApiError(error),
        },
      }));
    } finally {
      setDeletingProvider(null);
    }
  };

  return (
    <div className="bg-background min-h-dvh">
      <header className="border-border bg-card/80 sticky top-0 z-20 border-b backdrop-blur-md">
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => router.back()}>
              <ArrowLeft className="size-5" />
            </button>
            <Link href="/my-trips" className="flex items-center gap-2">
              <span className="bg-accent flex size-7 items-center justify-center rounded-full text-white">
                <Compass size={16} />
              </span>
              <span className="text-sm font-bold tracking-tight">
                PlanMyTravel<span className="text-accent">.</span>
              </span>
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-6 px-4 py-8 sm:px-6">
        <div className="space-y-1.5">
          <h1 className="font-heading text-2xl font-bold tracking-tight">
            AI Provider Settings (BYOK)
          </h1>
          <p className="text-muted-foreground text-sm">
            Bring your own Groq and Tavily API keys for your trips. Each
            provider resolves independently, and keys are encrypted before
            storage.
          </p>
        </div>

        {isSessionPending ? (
          <Card>
            <CardContent className="flex items-center gap-3 py-8">
              <Spinner />
              <span className="text-muted-foreground text-sm">
                Checking account session…
              </span>
            </CardContent>
          </Card>
        ) : !isAuthenticated ? (
          <Card>
            <CardHeader>
              <CardTitle>Sign in to manage personal API keys</CardTitle>
              <CardDescription>
                Guest sessions use platform-managed credentials when available
                and cannot store personal API keys.
              </CardDescription>
            </CardHeader>
            <CardFooter className="flex-wrap gap-2">
              <Link
                href="/login?next=%2Fsettings%2Fproviders"
                className="bg-primary text-primary-foreground hover:bg-primary/90 inline-flex h-9 items-center gap-2 rounded-xl px-4 text-sm font-medium"
              >
                <LogIn size={15} />
                Sign in to continue
              </Link>
              <Link
                href="/my-trips"
                className="border-border hover:bg-muted inline-flex h-9 items-center rounded-xl border px-4 text-sm font-medium"
              >
                Back to My Trips
              </Link>
            </CardFooter>
          </Card>
        ) : (
          <>
            {loadError && (
              <Alert variant="destructive">
                <AlertTriangle className="size-4" />
                <AlertTitle>Unable to load provider settings</AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>{loadError}</span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void loadSettings()}
                  >
                    <RefreshCw size={13} />
                    Retry
                  </Button>
                </AlertDescription>
              </Alert>
            )}

            {loading && providers.length === 0 ? (
              <Card>
                <CardContent className="flex items-center gap-3 py-8">
                  <Spinner />
                  <span className="text-muted-foreground text-sm">
                    Loading provider settings…
                  </span>
                </CardContent>
              </Card>
            ) : (
              <div className="grid gap-5">
                {providers.map((item) => {
                  const help = PROVIDER_HELP[item.provider];
                  const draft = draftKeys[item.provider];
                  const isSaving = savingProvider === item.provider;
                  const isValidating = validatingProvider === item.provider;
                  const isDeleting = deletingProvider === item.provider;
                  const busy = isSaving || isValidating || isDeleting;
                  const feedback = cardFeedback[item.provider];
                  const validatedText = formatDateTime(item.last_validated_at);

                  return (
                    <Card key={item.provider}>
                      <CardHeader>
                        <div className="space-y-1">
                          <CardTitle className="flex flex-wrap items-center gap-2">
                            <span>{item.display_name}</span>
                            {sourceBadge(item)}
                            {item.configured && statusBadge(item.status)}
                          </CardTitle>
                          <CardDescription>{help.hint}</CardDescription>
                        </div>
                        <CardAction>
                          <a
                            href={help.docsUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-xs font-medium underline-offset-4 hover:underline"
                          >
                            {help.docsLabel}
                            <ExternalLink size={12} />
                          </a>
                        </CardAction>
                      </CardHeader>

                      <CardContent className="space-y-4">
                        <div className="border-border bg-muted/40 grid gap-2 rounded-xl border p-3 text-xs sm:grid-cols-2">
                          <div>
                            <p className="text-muted-foreground font-medium">
                              Stored personal key
                            </p>
                            <p className="mt-0.5 font-mono text-sm">
                              {item.configured && item.masked_key
                                ? item.masked_key
                                : 'None configured'}
                            </p>
                          </div>
                          <div>
                            <p className="text-muted-foreground font-medium">
                              Platform fallback &amp; last check
                            </p>
                            <p className="mt-0.5">
                              {item.admin_fallback_available
                                ? 'Platform fallback available if personal key is removed'
                                : 'No platform fallback configured'}
                            </p>
                            {validatedText && (
                              <p className="text-muted-foreground mt-0.5">
                                Last verified: {validatedText}
                              </p>
                            )}
                          </div>
                        </div>

                        {item.configured &&
                          item.last_error_message &&
                          item.status !== 'active' && (
                            <Alert variant="destructive">
                              <AlertTriangle className="size-4" />
                              <AlertTitle>Key attention needed</AlertTitle>
                              <AlertDescription>
                                {item.last_error_message}
                              </AlertDescription>
                            </Alert>
                          )}

                        {feedback && (
                          <Alert
                            variant={
                              feedback.type === 'error'
                                ? 'destructive'
                                : 'default'
                            }
                          >
                            {feedback.type === 'error' ? (
                              <AlertTriangle className="size-4" />
                            ) : (
                              <CheckCircle2 className="size-4" />
                            )}
                            <AlertTitle>
                              {feedback.type === 'error'
                                ? 'Action needed'
                                : 'Success'}
                            </AlertTitle>
                            <AlertDescription>
                              {feedback.message}
                              {feedback.timestamp
                                ? ` (${feedback.timestamp})`
                                : ''}
                            </AlertDescription>
                          </Alert>
                        )}

                        <form
                          className="space-y-3"
                          onSubmit={(event) => {
                            event.preventDefault();
                            void handleSave(item.provider);
                          }}
                        >
                          <div className="space-y-1.5">
                            <label
                              htmlFor={`provider-key-${item.provider}`}
                              className="text-xs font-medium"
                            >
                              {item.configured
                                ? `Replace ${item.display_name} key`
                                : `Add ${item.display_name} key`}
                            </label>
                            <PasswordField
                              id={`provider-key-${item.provider}`}
                              value={draft}
                              onChange={(event) =>
                                setDraftKeys((prev) => ({
                                  ...prev,
                                  [item.provider]: event.target.value,
                                }))
                              }
                              placeholder={help.placeholder}
                              autoComplete="off"
                              spellCheck={false}
                              disabled={busy}
                            />
                            <p className="text-muted-foreground text-xs">
                              For your security, saved keys are never sent back
                              to the browser or prefilled here.
                            </p>
                          </div>

                          <div className="flex flex-wrap items-center gap-2">
                            <Button
                              type="submit"
                              size="sm"
                              disabled={busy || draft.trim().length < 8}
                            >
                              {isSaving && <Spinner className="size-3.5" />}
                              {isSaving
                                ? 'Verifying & saving…'
                                : item.configured
                                  ? 'Replace Key'
                                  : 'Save Key'}
                            </Button>

                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={
                                busy || (!draft.trim() && !item.configured)
                              }
                              onClick={() => void handleValidate(item)}
                            >
                              {isValidating && <Spinner className="size-3.5" />}
                              {isValidating
                                ? 'Testing…'
                                : draft.trim()
                                  ? 'Test Entered Key'
                                  : 'Verify Saved Key'}
                            </Button>

                            {item.configured && (
                              <Button
                                type="button"
                                size="sm"
                                variant="destructive"
                                disabled={busy}
                                onClick={() => setConfirmDeleteItem(item)}
                              >
                                <Trash2 size={14} />
                                Remove Key
                              </Button>
                            )}
                          </div>
                        </form>
                      </CardContent>
                    </Card>
                  );
                })}
              </div>
            )}

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <ShieldCheck size={17} />
                  How BYOK &amp; Security Work
                </CardTitle>
              </CardHeader>
              <CardContent className="text-muted-foreground space-y-2.5 text-xs leading-relaxed sm:text-sm">
                <p>
                  <strong className="text-foreground">
                    1. Priority order:
                  </strong>{' '}
                  Each provider checks your personal key first. If you have not
                  saved a key for a provider, PlanMyTravel uses the
                  administrator-managed key if available.
                </p>
                <Separator />
                <p>
                  <strong className="text-foreground">
                    2. No silent fallback on your key:
                  </strong>{' '}
                  If you save a personal key and it becomes invalid or hits its
                  quota, PlanMyTravel stops and reports the issue clearly
                  instead of silently charging a shared platform key.
                </p>
                <Separator />
                <p>
                  <strong className="text-foreground">
                    3. Encryption &amp; privacy:
                  </strong>{' '}
                  Keys are verified server-side, encrypted at rest using
                  authenticated AES-256-GCM encryption, and never persisted in
                  browser storage, trip snapshots, or AI checkpoints.
                </p>
              </CardContent>
            </Card>
          </>
        )}
      </main>

      <Dialog
        open={confirmDeleteItem !== null}
        onOpenChange={(open) => {
          if (!open && !deletingProvider) {
            setConfirmDeleteItem(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              Remove {confirmDeleteItem?.display_name} key?
            </DialogTitle>
            <DialogDescription>
              {confirmDeleteItem?.admin_fallback_available
                ? 'Your trips will fall back to the platform-managed key if available.'
                : 'No platform fallback key is configured on the server, so features using this provider will be unavailable until you add another key.'}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={Boolean(deletingProvider)}
              onClick={() => setConfirmDeleteItem(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={Boolean(deletingProvider)}
              onClick={() => void handleConfirmDelete()}
            >
              {deletingProvider && <Spinner className="size-3.5" />}
              {deletingProvider ? 'Removing…' : 'Remove Key'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
