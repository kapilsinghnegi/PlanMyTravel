import { createNeonAuth } from '@neondatabase/auth/next/server';

function stripInlineEnvComment(raw: string | undefined): string {
  if (!raw) return '';
  return raw.split(/\s+#/)[0]?.trim() ?? '';
}

function resolveAuthBaseUrl(): string {
  const value =
    stripInlineEnvComment(process.env.NEON_AUTH_BASE_URL) ||
    stripInlineEnvComment(process.env.BETTER_AUTH_URL);
  return value.replace(/\/$/, '');
}

function resolveCookieSecret(): string {
  return (
    stripInlineEnvComment(process.env.NEON_AUTH_COOKIE_SECRET) ||
    stripInlineEnvComment(process.env.BETTER_AUTH_SECRET)
  );
}

const baseUrl = resolveAuthBaseUrl();
const cookieSecret = resolveCookieSecret();

export const auth = createNeonAuth({
  baseUrl,
  cookies: {
    secret: cookieSecret,
  },
});
