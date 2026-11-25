'use client';

import { Suspense, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { ArrowRight, CheckCircle2, KeyRound } from 'lucide-react';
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
import { sanitizePostLoginRedirect } from '@/features/trip-creation/types';
import { authClient } from '@/lib/auth/client';

function ForgotPasswordForm() {
  const searchParams = useSearchParams();
  const nextPath = useMemo(
    () => sanitizePostLoginRedirect(searchParams.get('next')),
    [searchParams]
  );

  const [email, setEmail] = useState(searchParams.get('email') ?? '');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleRequestReset(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setError('Enter the email address associated with your account.');
      return;
    }

    setIsSubmitting(true);
    setError(null);

    try {
      const resetPath = buildAuthQueryHref('/reset-password', {
        email: trimmedEmail,
        next: nextPath,
      });
      const redirectTo =
        typeof window !== 'undefined'
          ? `${window.location.origin}${resetPath}`
          : resetPath;

      const linkRes = await authClient.requestPasswordReset({
        email: trimmedEmail,
        redirectTo,
      });

      if (linkRes.error) {
        // Fallback check for OTP-based password reset if link flow isn't active
        const otpRes = await authClient.emailOtp.sendVerificationOtp({
          email: trimmedEmail,
          type: 'forget-password',
        });
        if (otpRes.error) {
          setError(extractAuthErrorInfo(linkRes.error).message);
          return;
        }
      }

      setSubmitted(true);
    } catch (err) {
      setError(extractAuthErrorInfo(err).message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthShell>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <KeyRound className="text-accent size-5" />
            Reset your password
          </CardTitle>
          <CardDescription>
            Enter your email address and we&apos;ll send instructions to set a new
            password.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {error && (
            <Alert variant="destructive">
              <AlertTitle>Request failed</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          {submitted ? (
            <div className="space-y-4">
              <Alert>
                <CheckCircle2 className="size-4" />
                <AlertTitle>Check your inbox</AlertTitle>
                <AlertDescription>
                  If an account exists for{' '}
                  <span className="font-medium">{email.trim()}</span>, we&apos;ve
                  sent password reset instructions.
                </AlertDescription>
              </Alert>

              <Link
                href={buildAuthQueryHref('/reset-password', {
                  email: email.trim(),
                  next: nextPath,
                })}
                className="border-border hover:bg-muted inline-flex h-9 w-full items-center justify-center gap-2 rounded-xl border px-3 text-sm font-medium transition-colors"
              >
                Enter verification code or token
                <ArrowRight className="size-4" />
              </Link>
            </div>
          ) : (
            <form
              onSubmit={handleRequestReset}
              className="space-y-3.5"
              noValidate
            >
              <div className="space-y-1.5">
                <label htmlFor="forgot-email" className="text-sm font-medium">
                  Email address
                </label>
                <Input
                  id="forgot-email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (error) setError(null);
                  }}
                  disabled={isSubmitting}
                />
              </div>

              <Button type="submit" className="w-full" disabled={isSubmitting}>
                {isSubmitting ? (
                  <>
                    <Spinner className="size-4" />
                    Sending instructions…
                  </>
                ) : (
                  <>
                    Send reset instructions
                    <ArrowRight className="size-4" />
                  </>
                )}
              </Button>
            </form>
          )}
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
            Create an account
          </Link>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}

export default function ForgotPasswordPage() {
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
      <ForgotPasswordForm />
    </Suspense>
  );
}
