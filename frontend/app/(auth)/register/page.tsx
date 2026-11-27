'use client';

import { Suspense, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowRight, Check, Circle, UserPlus } from 'lucide-react';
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
  evaluatePasswordStrength,
  extractAuthErrorInfo,
} from '@/features/auth/utils';
import { clearAllTripCaches } from '@/features/trip-creation/services/trip-cache';
import { sanitizePostLoginRedirect } from '@/features/trip-creation/types';
import { clearOperationNotificationsForSession } from '@/features/trip-creation/services/operation-notifications';
import { authClient, clearAuthTokenCache } from '@/lib/auth/client';
import { ensureServerGuestSession } from '@/features/trip-creation/services/trip-api';

function RegisterForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextPath = useMemo(
    () => sanitizePostLoginRedirect(searchParams.get('next')),
    [searchParams]
  );

  const { data: sessionData, isPending: isSessionPending } =
    authClient.useSession();

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isGoogleLoading, setIsGoogleLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const passwordCheck = useMemo(
    () => evaluatePasswordStrength(password),
    [password]
  );

  useEffect(() => {
    if (!isSessionPending && sessionData?.user) {
      router.replace(nextPath);
    }
  }, [isSessionPending, nextPath, router, sessionData]);

  async function handleRegister(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedName = name.trim();
    const trimmedEmail = email.trim();

    if (!trimmedName) {
      setError('Enter your name so we can personalize your account.');
      return;
    }
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setError('Enter a valid email address.');
      return;
    }
    if (!passwordCheck.isValid) {
      setError(
        'Choose a password with at least 8 characters, including a letter and a number.'
      );
      return;
    }
    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setIsSubmitting(true);
    setError(null);

    const verifyHref = buildAuthQueryHref('/verify-email', {
      email: trimmedEmail,
      next: nextPath,
    });

    try {
      const result = await authClient.signUp.email({
        name: trimmedName,
        email: trimmedEmail,
        password,
        callbackURL: verifyHref,
      });

      if (result.error) {
        setError(extractAuthErrorInfo(result.error).message);
        return;
      }

      clearAuthTokenCache();
      clearAllTripCaches();
      clearOperationNotificationsForSession();

      const hasToken = Boolean(
        result.data &&
        'token' in result.data &&
        typeof result.data.token === 'string' &&
        result.data.token
      );
      if (hasToken) {
        router.replace(nextPath);
        return;
      }

      try {
        await authClient.emailOtp.sendVerificationOtp({
          email: trimmedEmail,
          type: 'email-verification',
        });
      } catch {
        // Proceed to verification page even if Neon Auth dispatched OTP on sign-up
      }

      router.replace(verifyHref);
    } catch (err) {
      setError(extractAuthErrorInfo(err).message);
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleGoogleSignUp() {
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
              Checking your session…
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
          <CardTitle className="flex items-center gap-2">
            <UserPlus className="text-accent size-5" />
            Create your account
          </CardTitle>
          <CardDescription>
            Save your itineraries, claim guest trips, and access your travel
            plans from anywhere.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-5">
          {error && (
            <Alert variant="destructive">
              <AlertTitle>Registration failed</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          <Button
            type="button"
            variant="outline"
            className="w-full"
            disabled={isGoogleLoading || isSubmitting}
            onClick={handleGoogleSignUp}
          >
            {isGoogleLoading ? (
              <Spinner className="size-4" />
            ) : (
              <GoogleIcon className="size-4" />
            )}
            Sign up with Google
          </Button>

          <div className="relative flex items-center py-0.5">
            <Separator className="flex-1" />
            <span className="text-muted-foreground mx-3 shrink text-xs">
              or sign up with email
            </span>
            <Separator className="flex-1" />
          </div>

          <form onSubmit={handleRegister} className="space-y-3.5" noValidate>
            <div className="space-y-1.5">
              <label htmlFor="register-name" className="text-sm font-medium">
                Full name
              </label>
              <Input
                id="register-name"
                type="text"
                autoComplete="name"
                placeholder="Alex Morgan"
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isSubmitting || isGoogleLoading}
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="register-email" className="text-sm font-medium">
                Email address
              </label>
              <Input
                id="register-email"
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
              <label
                htmlFor="register-password"
                className="text-sm font-medium"
              >
                Password
              </label>
              <PasswordField
                id="register-password"
                autoComplete="new-password"
                placeholder="At least 8 characters"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isSubmitting || isGoogleLoading}
              />

              {password.length > 0 && (
                <ul className="text-muted-foreground grid gap-1 pt-1 text-xs">
                  <li className="flex items-center gap-1.5">
                    {passwordCheck.minLength ? (
                      <Check className="size-3.5 text-emerald-600" />
                    ) : (
                      <Circle className="size-3" />
                    )}
                    At least 8 characters
                  </li>
                  <li className="flex items-center gap-1.5">
                    {passwordCheck.hasLetter ? (
                      <Check className="size-3.5 text-emerald-600" />
                    ) : (
                      <Circle className="size-3" />
                    )}
                    Contains a letter
                  </li>
                  <li className="flex items-center gap-1.5">
                    {passwordCheck.hasNumber ? (
                      <Check className="size-3.5 text-emerald-600" />
                    ) : (
                      <Circle className="size-3" />
                    )}
                    Contains a number
                  </li>
                </ul>
              )}
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="register-confirm-password"
                className="text-sm font-medium"
              >
                Confirm password
              </label>
              <PasswordField
                id="register-confirm-password"
                autoComplete="new-password"
                placeholder="Re-enter your password"
                value={confirmPassword}
                onChange={(e) => {
                  setConfirmPassword(e.target.value);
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
                  Creating account…
                </>
              ) : (
                <>
                  Create account
                  <ArrowRight className="size-4" />
                </>
              )}
            </Button>
          </form>
        </CardContent>

        <CardFooter className="text-muted-foreground flex flex-wrap items-center justify-between gap-2 text-xs">
          <span>
            Already have an account?{' '}
            <Link
              href={buildAuthQueryHref('/login', { next: nextPath })}
              className="text-foreground hover:text-accent font-medium underline-offset-4 hover:underline"
            >
              Sign in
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

export default function RegisterPage() {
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
      <RegisterForm />
    </Suspense>
  );
}
