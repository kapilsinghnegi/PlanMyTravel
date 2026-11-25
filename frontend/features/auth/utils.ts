import { TripApiError, userFacingApiError } from '@/features/trip-creation/services/trip-api';

interface BetterAuthErrorLike {
  message?: string;
  code?: string;
  status?: number;
  statusText?: string;
}

export function extractAuthErrorInfo(error: unknown): {
  code: string | null;
  status: number | null;
  message: string;
} {
  if (!error) {
    return {
      code: null,
      status: null,
      message: 'Something went wrong. Please try again.',
    };
  }

  if (error instanceof TripApiError) {
    return {
      code: error.code,
      status: error.status,
      message: userFacingApiError(error),
    };
  }

  if (typeof error === 'object') {
    const errObj = error as BetterAuthErrorLike;
    const code = typeof errObj.code === 'string' ? errObj.code : null;
    const status = typeof errObj.status === 'number' ? errObj.status : null;
    const rawMsg =
      typeof errObj.message === 'string' && errObj.message.trim()
        ? errObj.message.trim()
        : '';

    if (code === 'INVALID_EMAIL_OR_PASSWORD') {
      return {
        code,
        status,
        message: 'Incorrect email or password. Please check your credentials.',
      };
    }
    if (code === 'EMAIL_NOT_VERIFIED') {
      return {
        code,
        status,
        message: 'Please verify your email address before signing in.',
      };
    }
    if (
      code === 'USER_ALREADY_EXISTS' ||
      code === 'USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL'
    ) {
      return {
        code,
        status,
        message: 'An account with this email already exists. Try signing in instead.',
      };
    }
    if (code === 'INVALID_OTP' || code === 'OTP_EXPIRED') {
      return {
        code,
        status,
        message: 'That verification code is invalid or expired. Request a new code and try again.',
      };
    }
    if (code === 'TOO_MANY_ATTEMPTS' || status === 429) {
      return {
        code,
        status,
        message: 'Too many attempts. Please wait a moment and try again.',
      };
    }
    if (rawMsg) {
      return { code, status, message: rawMsg };
    }
  }

  if (error instanceof Error && error.message.trim()) {
    return { code: null, status: null, message: error.message.trim() };
  }

  return {
    code: null,
    status: null,
    message: 'Something went wrong. Please try again.',
  };
}

export function isEmailNotVerifiedError(error: unknown): boolean {
  const info = extractAuthErrorInfo(error);
  if (info.code === 'EMAIL_NOT_VERIFIED') {
    return true;
  }
  return (
    info.status === 403 && info.message.toLowerCase().includes('verif')
  );
}

export interface PasswordStrength {
  minLength: boolean;
  hasLetter: boolean;
  hasNumber: boolean;
  isValid: boolean;
  score: 0 | 1 | 2 | 3;
  label: 'Weak' | 'Fair' | 'Strong';
}

export function evaluatePasswordStrength(password: string): PasswordStrength {
  const minLength = password.length >= 8;
  const hasLetter = /[A-Za-z]/.test(password);
  const hasNumber = /\d/.test(password);
  const score = ((minLength ? 1 : 0) +
    (hasLetter ? 1 : 0) +
    (hasNumber ? 1 : 0)) as 0 | 1 | 2 | 3;

  return {
    minLength,
    hasLetter,
    hasNumber,
    isValid: minLength && hasLetter && hasNumber,
    score,
    label: score === 3 ? 'Strong' : score === 2 ? 'Fair' : 'Weak',
  };
}

export function buildAuthQueryHref(
  pathname: string,
  params: Record<string, string | null | undefined>
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value && value.trim()) {
      search.set(key, value.trim());
    }
  }
  const qs = search.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}
