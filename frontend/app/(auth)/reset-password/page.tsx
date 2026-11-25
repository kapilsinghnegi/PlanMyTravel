'use client';

import { Suspense, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Check, Circle, KeyRound } from 'lucide-react';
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
import {
  AuthShell,
  PasswordField,
} from '@/features/auth/components/auth-shell';
import {
  buildAuthQueryHref,
  evaluatePasswordStrength,
  extractAuthErrorInfo,
} from '@/features/auth/utils';
import { sanitizePostLoginRedirect } from '@/features/trip-creation/types';
import { authClient, clearAuthTokenCache } from '@/lib/auth/client';

function ResetPasswordForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tokenFromQuery = searchParams.get('token') ?? '';
  const emailFromQuery = searchParams.get('email') ?? '';
  const nextPath = useMemo(
    () => sanitizePostLoginRedirect(searchParams.get('next')),
    [searchParams]
  );

  const [email, setEmail] = useState(emailFromQuery);
  const [otp, setOtp] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const usingTokenFlow = Boolean(tokenFromQuery.trim());
  const passwordCheck = useMemo(
    () => evaluatePasswordStrength(newPassword),
    [newPassword]
  );

  async function handleReset(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!passwordCheck.isValid) {
      setError(
        'Choose a password with at least 8 characters, including a letter and a number.'
      );
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    if (!usingTokenFlow) {
      if (!email.trim() || !email.includes('@')) {
        setError('Enter the email address for your account.');
        return;
      }
      if (!otp.trim()) {
        setError('Enter the reset code sent to your email.');
        return;
      }
    }

    setIsSubmitting(true);
    setError(null);

    try {
      const result = usingTokenFlow
        ? await authClient.resetPassword({
            newPassword,
            token: tokenFromQuery.trim(),
          })
        : await authClient.emailOtp.resetPassword({
            email: email.trim(),
            otp: otp.trim(),
            password: newPassword,
          });

      if (result.error) {
        setError(extractAuthErrorInfo(result.error).message);
        return;
      }

      clearAuthTokenCache();
      router.replace(
        buildAuthQueryHref('/login', {
          email: email.trim() || undefined,
          reset: '1',
          next: nextPath,
        })
      );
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
            Choose a new password
          </CardTitle>
          <CardDescription>
            {usingTokenFlow
              ? 'Enter a strong new password for your PlanMyTravel account.'
              : 'Enter the reset code from your email along with your new password.'}
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {error && (
            <Alert variant="destructive">
              <AlertTitle>Could not reset password</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          <form onSubmit={handleReset} className="space-y-3.5" noValidate>
            {!usingTokenFlow && (
              <>
                <div className="space-y-1.5">
                  <label htmlFor="reset-email" className="text-sm font-medium">
                    Email address
                  </label>
                  <Input
                    id="reset-email"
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

                <div className="space-y-1.5">
                  <label htmlFor="reset-otp" className="text-sm font-medium">
                    Reset code
                  </label>
                  <Input
                    id="reset-otp"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    placeholder="Enter verification code"
                    value={otp}
                    onChange={(e) => {
                      setOtp(e.target.value.trim());
                      if (error) setError(null);
                    }}
                    disabled={isSubmitting}
                    className="font-mono tracking-widest"
                  />
                </div>
              </>
            )}

            <div className="space-y-1.5">
              <label htmlFor="reset-password" className="text-sm font-medium">
                New password
              </label>
              <PasswordField
                id="reset-password"
                autoComplete="new-password"
                placeholder="At least 8 characters"
                value={newPassword}
                onChange={(e) => {
                  setNewPassword(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isSubmitting}
              />

              {newPassword.length > 0 && (
                <ul className="text-muted-foreground grid gap-1 pt-1 text-xs">
                  <li className="flex items-center gap-1.5">
                    {passwordCheck.minLength ? (
                      <Check className="text-emerald-600 size-3.5" />
                    ) : (
                      <Circle className="size-3" />
                    )}
                    At least 8 characters
                  </li>
                  <li className="flex items-center gap-1.5">
                    {passwordCheck.hasLetter ? (
                      <Check className="text-emerald-600 size-3.5" />
                    ) : (
                      <Circle className="size-3" />
                    )}
                    Contains a letter
                  </li>
                  <li className="flex items-center gap-1.5">
                    {passwordCheck.hasNumber ? (
                      <Check className="text-emerald-600 size-3.5" />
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
                htmlFor="reset-confirm-password"
                className="text-sm font-medium"
              >
                Confirm new password
              </label>
              <PasswordField
                id="reset-confirm-password"
                autoComplete="new-password"
                placeholder="Re-enter your new password"
                value={confirmPassword}
                onChange={(e) => {
                  setConfirmPassword(e.target.value);
                  if (error) setError(null);
                }}
                disabled={isSubmitting}
              />
            </div>

            <Button type="submit" className="w-full" disabled={isSubmitting}>
              {isSubmitting ? (
                <>
                  <Spinner className="size-4" />
                  Updating password…
                </>
              ) : (
                'Update password'
              )}
            </Button>
          </form>
        </CardContent>

        <CardFooter className="text-muted-foreground flex flex-wrap items-center justify-between gap-2 text-xs">
          <Link
            href={buildAuthQueryHref('/forgot-password', {
              email: email.trim() || undefined,
              next: nextPath,
            })}
            className="hover:text-foreground"
          >
            Request another reset
          </Link>
          <Link
            href={buildAuthQueryHref('/login', { next: nextPath })}
            className="text-foreground hover:text-accent font-medium underline-offset-4 hover:underline"
          >
            Back to sign in
          </Link>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}

export default function ResetPasswordPage() {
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
      <ResetPasswordForm />
    </Suspense>
  );
}
