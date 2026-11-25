import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockUseSession = vi.fn();
const mockSearchParamsGet = vi.fn();

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
  }),
  useSearchParams: () => ({
    get: mockSearchParamsGet,
  }),
}));

vi.mock('next-themes', () => ({
  useTheme: () => ({
    theme: 'light',
    resolvedTheme: 'light',
    setTheme: vi.fn(),
  }),
}));

vi.mock('next/link', () => ({
  default: ({
    href,
    children,
    ...rest
  }: {
    href: string;
    children?: React.ReactNode;
    [key: string]: unknown;
  }) => React.createElement('a', { href, ...rest }, children),
}));

vi.mock('@/lib/auth/client', () => ({
  authClient: {
    useSession: () => mockUseSession(),
    getSession: vi.fn(),
    signIn: { email: vi.fn(), social: vi.fn() },
    signUp: { email: vi.fn() },
    signOut: vi.fn(),
    emailOtp: {
      sendVerificationOtp: vi.fn(),
      verifyEmail: vi.fn(),
      resetPassword: vi.fn(),
    },
    requestPasswordReset: vi.fn(),
    resetPassword: vi.fn(),
    token: vi.fn(),
  },
  clearAuthTokenCache: vi.fn(),
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue(null),
}));

import ForgotPasswordPage from '@/app/(auth)/forgot-password/page';
import LoginPage from '@/app/(auth)/login/page';
import RegisterPage from '@/app/(auth)/register/page';
import ResetPasswordPage from '@/app/(auth)/reset-password/page';
import VerifyEmailPage from '@/app/(auth)/verify-email/page';
import {
  buildAuthQueryHref,
  evaluatePasswordStrength,
  extractAuthErrorInfo,
  isEmailNotVerifiedError,
} from '@/features/auth/utils';
import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';

describe('auth utilities', () => {
  it('evaluates password requirements accurately', () => {
    expect(evaluatePasswordStrength('short').isValid).toBe(false);
    expect(evaluatePasswordStrength('onlyletters').isValid).toBe(false);
    expect(evaluatePasswordStrength('12345678').isValid).toBe(false);

    const strong = evaluatePasswordStrength('TravelPlan2026');
    expect(strong.isValid).toBe(true);
    expect(strong.score).toBe(3);
    expect(strong.label).toBe('Strong');
  });

  it('maps Better Auth errors and verification errors cleanly', () => {
    expect(
      extractAuthErrorInfo({ code: 'INVALID_EMAIL_OR_PASSWORD' }).message
    ).toContain('Incorrect email or password');
    expect(isEmailNotVerifiedError({ code: 'EMAIL_NOT_VERIFIED' })).toBe(true);
    expect(
      isEmailNotVerifiedError({ status: 403, message: 'Email not verified' })
    ).toBe(true);
    expect(isEmailNotVerifiedError({ code: 'INVALID_EMAIL_OR_PASSWORD' })).toBe(
      false
    );
  });

  it('builds sanitized query links cleanly', () => {
    expect(
      buildAuthQueryHref('/verify-email', {
        email: 'user@example.com',
        next: '/my-trips',
        empty: null,
      })
    ).toBe('/verify-email?email=user%40example.com&next=%2Fmy-trips');
  });
});

describe('auth pages and account sidebar UI', () => {
  beforeEach(() => {
    mockSearchParamsGet.mockReturnValue(null);
    mockUseSession.mockReturnValue({ data: null, isPending: false });
  });

  it('renders /login with email/password, Google OAuth, forgot password, and guest option', () => {
    const html = renderToStaticMarkup(React.createElement(LoginPage));
    expect(html).toContain('Sign in to PlanMyTravel');
    expect(html).toContain('Continue with Google');
    expect(html).toContain('Forgot password?');
    expect(html).toContain('Create an account');
    expect(html).toContain('Continue as guest');
  });

  it('renders loading state on /login while session resolves to avoid flash', () => {
    mockUseSession.mockReturnValue({ data: null, isPending: true });
    const html = renderToStaticMarkup(React.createElement(LoginPage));
    expect(html).toContain('Checking your session');
    expect(html).not.toContain('Continue as guest');
  });

  it('renders /register with name, email, password, confirm password, and Google sign-up', () => {
    const html = renderToStaticMarkup(React.createElement(RegisterPage));
    expect(html).toContain('Create your account');
    expect(html).toContain('Sign up with Google');
    expect(html).toContain('Full name');
    expect(html).toContain('Confirm password');
    expect(html).toContain('Continue as guest');
  });

  it('renders /verify-email with OTP input and resend action', () => {
    mockSearchParamsGet.mockImplementation((key: string) =>
      key === 'email' ? 'traveler@example.com' : null
    );
    const html = renderToStaticMarkup(React.createElement(VerifyEmailPage));
    expect(html).toContain('Verify your email');
    expect(html).toContain('traveler@example.com');
    expect(html).toContain('Resend verification code');
  });

  it('renders /forgot-password and /reset-password cleanly for OTP and token flows', () => {
    const forgotHtml = renderToStaticMarkup(
      React.createElement(ForgotPasswordPage)
    );
    expect(forgotHtml).toContain('Reset your password');
    expect(forgotHtml).toContain('Send reset instructions');

    const otpResetHtml = renderToStaticMarkup(
      React.createElement(ResetPasswordPage)
    );
    expect(otpResetHtml).toContain('Reset code');

    mockSearchParamsGet.mockImplementation((key: string) =>
      key === 'token' ? 'reset-token-123' : null
    );
    const tokenResetHtml = renderToStaticMarkup(
      React.createElement(ResetPasswordPage)
    );
    expect(tokenResetHtml).toContain('Choose a new password');
    expect(tokenResetHtml).not.toContain('Reset code');
  });

  it('renders authenticated user identity in TripSidebar and hides it in guest mode', () => {
    const authedHtml = renderToStaticMarkup(
      React.createElement(TripSidebar, {
        collapsed: false,
        setCollapsed: vi.fn(),
        activeView: 'overview',
        onSelectView: vi.fn(),
        isAuthenticated: true,
        user: { name: 'Asha Rao', email: 'asha@example.com' },
      })
    );
    expect(authedHtml).toContain('Asha Rao');
    expect(authedHtml).toContain('asha@example.com');
    expect(authedHtml).not.toContain('Guest session active');

    const guestHtml = renderToStaticMarkup(
      React.createElement(TripSidebar, {
        collapsed: false,
        setCollapsed: vi.fn(),
        activeView: 'overview',
        onSelectView: vi.fn(),
        isAuthenticated: false,
        user: null,
      })
    );
    expect(guestHtml).toContain('Guest');
    expect(guestHtml).toContain('Guest session active');
  });
});
