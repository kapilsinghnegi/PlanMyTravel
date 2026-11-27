'use client';

import { Suspense, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowRight, CheckCircle2, MailWarning } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
import {
  AuthShell,
  GoogleIcon,
  PasswordField,
} from '@/features/auth/components/auth-shell';
import {
  buildAuthQueryHref,
  extractAuthErrorInfo,
  isEmailNotVerifiedError,
} from '@/features/auth/utils';
import { clearAllTripCaches } from '@/features/trip-creation/services/trip-cache';
import { sanitizePostLoginRedirect } from '@/features/trip-creation/types';
import { clearOperationNotificationsForSession } from '@/features/trip-creation/services/operation-notifications';
import { authClient, clearAuthTokenCache } from '@/lib/auth/client';
import { ensureServerGuestSession } from '@/features/trip-creation/services/trip-api';

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextPath = useMemo(
    () => sanitizePostLoginRedirect(searchParams.get('next')),
    [searchParams]
  );
  const initialEmail = searchParams.get('email') ?? '';
  const justReset = searchParams.get('reset') === '1';
  const justVerified = searchParams.get('verified') === '1';

  const { data: sessionData, isPending: isSessionPending } =
    authClient.useSession();

  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isGoogleLoading, setIsGoogleLoading] = useState(false);
  const [isSendingOtp, setIsSendingOtp] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsVerificationEmail, setNeedsVerificationEmail] = useState<
    string | null
  >(null);

  useEffect(() => {
    if (!isSessionPending && sessionData?.user) {
      router.replace(nextPath);
    }
  }, [isSessionPending, nextPath, router, sessionData]);

  async function handleEmailSignIn(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setError('Enter your email and password.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    setNeedsVerificationEmail(null);

    try {
      const result = await authClient.signIn.email({
        email: trimmedEmail,
        password,
        callbackURL: nextPath,
      });

      if (result.error) {
        const info = extractAuthErrorInfo(result.error);
        setError(info.message);
        if (isEmailNotVerifiedError(result.error)) {
          setNeedsVerificationEmail(trimmedEmail);
        }
        return;
      }

      clearAuthTokenCache();
      clearAllTripCaches();
      clearOperationNotificationsForSession();
      router.replace(nextPath);
    } catch (err) {
      setError(extractAuthErrorInfo(err).message);
      if (isEmailNotVerifiedError(err)) {
        setNeedsVerificationEmail(trimmedEmail);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleSendVerificationOtp() {
    const targetEmail = (needsVerificationEmail ?? email).trim();
    if (!targetEmail || isSendingOtp) return;

    setIsSendingOtp(true);
    try {
      await authClient.emailOtp.sendVerificationOtp({
        email: targetEmail,
        type: 'email-verification',
      });
    } catch {
      // Proceed to /verify-email even if cooldown prevents duplicate dispatch
    } finally {
      setIsSendingOtp(false);
      router.push(
        buildAuthQueryHref('/verify-email', {
          email: targetEmail,
          next: nextPath,
        })
      );
    }
  }

  async function handleGoogleSignIn() {
    setError(null);
    setIsGoogleLoading(true);
    try {
      clearAuthTokenCache();
      clearAllTripCaches();
      clearOperationNotificationsForSession();
      const result = await authClient.signIn.social({
        provider: 'google',
        callbackURL: nextPath,
      });
      if (result.error) {
        setError(extractAuthErrorInfo(result.error).message);
        setIsGoogleLoading(false);
      }
    } catch (err) {
      setError(extractAuthErrorInfo(err).message);
      setIsGoogleLoading(false);
    }
  }

  async function handleContinueGuest() {
    clearAuthTokenCache();
    clearAllTripCaches();
    await ensureServerGuestSession().catch(() => null);
    router.replace(nextPath);
  }

  if (isSessionPending || sessionData?.user) {
    return (
      <AuthShell>
        <Card>
          <CardContent className="flex flex-col items-center justify-center gap-3 py-12 text-center">
            <Spinner className="size-6" />
            <p className="text-muted-foreground text-sm">
              {sessionData?.user
                ? 'Signed in — opening your workspace…'
                : 'Checking your session…'}
            </p>
          </CardContent>
        </Card>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <Card>
        <CardHeader>
          <CardTitle>Sign in to PlanMyTravel</CardTitle>
          <CardDescription>
            Access your saved trips across devices, or keep planning as a guest.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-5">
          {justReset && (
            <Alert>
              <CheckCircle2 className="size-4" />
              <AlertTitle>Password updated</AlertTitle>
              <AlertDescription>
                Sign in with your new password to continue.
              </AlertDescription>
            </Alert>
          )}

          {justVerified && (
            <Alert>
              <CheckCircle2 className="size-4" />
              <AlertTitle>Email verified</AlertTitle>
              <AlertDescription>
                Your email is verified. Sign in below to access your account.
              </AlertDescription>
            </Alert>
          )}

          {error && (
            <Alert variant="destructive">
              <MailWarning className="size-4" />
              <AlertTitle>Sign in failed</AlertTitle>
              <AlertDescription className="space-y-2">
                <p>{error}</p>
                {needsVerificationEmail && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={isSendingOtp}
                    onClick={handleSendVerificationOtp}
                  >
                    {isSendingOtp ? 'Sending code…' : 'Verify email address'}
                  </Button>
                )}
              </AlertDescription>
            </Alert>
          )}

          <Button
            type="button"
            variant="outline"
            className="w-full"
            disabled={isGoogleLoading || isSubmitting}
            onClick={handleGoogleSignIn}
          >
            {isGoogleLoading ? (
              <Spinner className="size-4" />
            ) : (
              <GoogleIcon className="size-4" />
            )}
            Continue with Google
          </Button>

          <div className="relative flex items-center py-0.5">
            <Separator className="flex-1" />
            <span className="text-muted-foreground mx-3 shrink text-xs">
              or sign in with email
            </span>
            <Separator className="flex-1" />
          </div>

          <form onSubmit={handleEmailSignIn} className="space-y-3.5" noValidate>
            <div className="space-y-1.5">
              <label htmlFor="login-email" className="text-sm font-medium">
                Email address
              </label>
              <Input
                id="login-email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isSubmitting || isGoogleLoading}
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex justify-between gap-3">
                <label htmlFor="login-password" className="text-sm font-medium">
                  Password
                </label>
                <Link
                  href={buildAuthQueryHref('/forgot-password', {
                    email: email.trim() || undefined,
                    next: nextPath,
                  })}
                  className="text-accent text-xs hover:underline"
                >
                  Forgot password?
                </Link>
              </div>

              <PasswordField
                id="login-password"
                autoComplete="current-password"
                placeholder="Enter your password"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isSubmitting || isGoogleLoading}
              />
            </div>

            <Button
              type="submit"
              className="w-full"
              disabled={isSubmitting || isGoogleLoading}
            >
              {isSubmitting ? (
                <>
                  <Spinner className="size-4" />
                  Signing in…
                </>
              ) : (
                <>
                  Sign in
                  <ArrowRight className="size-4" />
                </>
              )}
            </Button>
          </form>
        </CardContent>

        <CardFooter className="text-muted-foreground flex flex-wrap items-center justify-between gap-2 text-xs">
          <span>
            New here?{' '}
            <Link
              href={buildAuthQueryHref('/register', { next: nextPath })}
              className="text-foreground hover:text-accent font-medium underline-offset-4 hover:underline"
            >
              Create an account
            </Link>
          </span>
          <Button
            variant="link"
            className="text-foreground text-xs font-medium hover:underline"
            disabled={isSubmitting || isGoogleLoading}
            onClick={handleContinueGuest}
          >
            Continue as guest
          </Button>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <AuthShell>
          <Card>
            <CardContent className="flex justify-center py-12">
              <Spinner className="size-6" />
            </CardContent>
          </Card>
        </AuthShell>
      }
    >
      <LoginForm />
    </Suspense>
  );
}
