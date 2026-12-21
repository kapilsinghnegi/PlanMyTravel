'use client';

import { Suspense, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { CheckCircle2, MailCheck, RefreshCw } from 'lucide-react';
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
import { Spinner } from '@/components/ui/spinner';
import { AuthShell } from '@/features/auth/components/auth-shell';
import {
  buildAuthQueryHref,
  extractAuthErrorInfo,
} from '@/features/auth/utils';
import { clearAllTripCaches } from '@/features/trip-creation/services/trip-cache';
import { sanitizePostLoginRedirect } from '@/features/trip-creation/types';
import { clearOperationNotificationsForSession } from '@/features/trip-creation/services/operation-notifications';
import { authClient, clearAuthTokenCache } from '@/lib/auth/client';
import { notify } from '@/lib/notifications';
import { toast } from '@/components/ui/toast';

const RESEND_COOLDOWN_SECONDS = 60;

function VerifyEmailForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextPath = useMemo(
    () => sanitizePostLoginRedirect(searchParams.get('next')),
    [searchParams]
  );

  const [email, setEmail] = useState(searchParams.get('email') ?? '');
  const [otp, setOtp] = useState('');
  const [isVerifying, setIsVerifying] = useState(false);
  const [isResending, setIsResending] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [resendMessage, setResendMessage] = useState<string | null>(null);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setInterval(() => {
      setCooldown((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [cooldown]);

  async function handleVerify(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedEmail = email.trim();
    const trimmedOtp = otp.trim();

    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setError('Enter the email address you registered with.');
      return;
    }
    if (trimmedOtp.length < 4) {
      setError('Enter the verification code sent to your email.');
      return;
    }

    setIsVerifying(true);
    setError(null);
    setResendMessage(null);

    try {
      const result = await authClient.emailOtp.verifyEmail({
        email: trimmedEmail,
        otp: trimmedOtp,
      });

      if (result.error) {
        setError(extractAuthErrorInfo(result.error).message);
        return;
      }

      clearAuthTokenCache();
      clearAllTripCaches();
      clearOperationNotificationsForSession();
      notify.success({
        title: 'Email verified',
        description: 'Welcome to PlanMyTravel.',
        dedupeKey: 'auth:email-verified',
      });

      const sessionRes = await authClient.getSession().catch(() => null);
      if (sessionRes?.data?.user) {
        router.replace(nextPath);
      } else {
        router.replace(
          buildAuthQueryHref('/login', {
            email: trimmedEmail,
            verified: '1',
            next: nextPath,
          })
        );
      }
    } catch (err) {
      setError(extractAuthErrorInfo(err).message);
    } finally {
      setIsVerifying(false);
    }
  }

  async function handleResendCode() {
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setError('Enter a valid email address to resend a code.');
      return;
    }
    if (cooldown > 0 || isResending) return;

    setIsResending(true);
    setError(null);
    setResendMessage(null);

    try {
      const result = await authClient.emailOtp.sendVerificationOtp({
        email: trimmedEmail,
        type: 'email-verification',
      });
      if (result.error) {
        setError(extractAuthErrorInfo(result.error).message);
        return;
      }
      setCooldown(RESEND_COOLDOWN_SECONDS);
      setResendMessage(`We sent a fresh verification code to ${trimmedEmail}.`);
    } catch (err) {
      setError(extractAuthErrorInfo(err).message);
    } finally {
      setIsResending(false);
    }
  }

  return (
    <AuthShell>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <MailCheck className="text-accent size-5" />
            Verify your email
          </CardTitle>
          <CardDescription>
            Enter the verification code sent to your inbox to activate your
            PlanMyTravel account.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {error && (
            <Alert variant="destructive">
              <AlertTitle>Verification failed</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          {resendMessage && (
            <Alert>
              <CheckCircle2 className="size-4" />
              <AlertDescription>{resendMessage}</AlertDescription>
            </Alert>
          )}

          <form onSubmit={handleVerify} className="space-y-3.5" noValidate>
            <div className="space-y-1.5">
              <label htmlFor="verify-email" className="text-sm font-medium">
                Email address
              </label>
              <Input
                id="verify-email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isVerifying}
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="verify-otp" className="text-sm font-medium">
                Verification code
              </label>
              <Input
                id="verify-otp"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="Enter 6-digit code"
                value={otp}
                onChange={(e) => {
                  setOtp(e.target.value.trim());
                  if (error) setError(null);
                }}
                disabled={isVerifying}
                className="font-mono tracking-widest"
              />
            </div>

            <Button type="submit" className="w-full" disabled={isVerifying}>
              {isVerifying ? (
                <>
                  <Spinner className="size-4" />
                  Verifying…
                </>
              ) : (
                'Verify email & continue'
              )}
            </Button>
          </form>

          <Button
            type="button"
            variant="outline"
            className="w-full"
            disabled={cooldown > 0 || isResending || isVerifying}
            onClick={handleResendCode}
          >
            {isResending ? (
              <Spinner className="size-4" />
            ) : (
              <RefreshCw className="size-4" />
            )}
            {cooldown > 0
              ? `Resend code in ${cooldown}s`
              : 'Resend verification code'}
          </Button>
        </CardContent>

        <CardFooter className="text-muted-foreground flex flex-wrap items-center justify-between gap-2 text-xs">
          <Link
            href={buildAuthQueryHref('/login', {
              email: email.trim() || undefined,
              next: nextPath,
            })}
            className="text-foreground hover:text-accent font-medium underline-offset-4 hover:underline"
          >
            Back to sign in
          </Link>
          <Link
            href={buildAuthQueryHref('/register', { next: nextPath })}
            className="hover:text-foreground"
          >
            Use another email
          </Link>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}

export default function VerifyEmailPage() {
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
      <VerifyEmailForm />
    </Suspense>
  );
}
