import type { NextConfig } from 'next';

import { normalizeApiServerUrl } from './lib/api-base-url';

// Server-only upstream for the /api/v1 proxy rewrite below. Throws a clear
// configuration error at startup when missing or malformed. Never expose
// this value to the browser (no NEXT_PUBLIC_ prefix): browsers call the
// same-origin /api/v1 path so guest cookies stay first-party.
const apiServerUrl = normalizeApiServerUrl(process.env.API_SERVER_URL);

const nextConfig: NextConfig = {
  /* config options here */
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'upload.wikimedia.org',
        pathname: '/**',
      },
      {
        protocol: 'https',
        hostname: 'thumb.wikimedia.org',
        pathname: '/**',
      },
      {
        protocol: 'https',
        hostname: 'commons.wikimedia.org',
        pathname: '/**',
      },
      {
        protocol: 'https',
        hostname: 'images.unsplash.com',
        pathname: '/**',
      },
    ],
  },
  experimental: {
    agentFeedback: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      '*.css': {
        loaders: ['@tailwindcss/turbopack'],
        as: '*.css',
      },
    },
  },
  async rewrites() {
    // Proxy same-origin /api/v1/* browser requests to the backend server-side
    // so Set-Cookie responses land under the frontend origin (first-party)
    // instead of being rejected as third-party cookies on the Render domain.
    return [
      {
        source: '/api/v1/:path*',
        destination: `${apiServerUrl}/:path*`,
      },
    ];
  },
  async headers() {
    const isProd = process.env.NODE_ENV === 'production';
    // The browser API origin is now 'self' via the rewrite above; keep the
    // upstream origin in connect-src as well to preserve prior CSP behavior
    // for any direct server-side or future cross-origin fetches.
    const apiOrigin = new URL(apiServerUrl).origin;
    const scriptSrc = isProd
      ? "script-src 'self' 'unsafe-inline'"
      : "script-src 'self' 'unsafe-inline' 'unsafe-eval'";
    const csp = [
      "default-src 'self'",
      scriptSrc,
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data: blob: https://upload.wikimedia.org https://thumb.wikimedia.org https://commons.wikimedia.org https:",
      "font-src 'self' data:",
      `connect-src 'self' ${apiOrigin} https://*.neon.tech`,
      "frame-ancestors 'none'",
      "base-uri 'self'",
      "form-action 'self'",
    ].join('; ');

    const securityHeaders = [
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
      { key: 'X-Frame-Options', value: 'DENY' },
      { key: 'Content-Security-Policy', value: csp },
    ];
    if (isProd) {
      securityHeaders.push({
        key: 'Strict-Transport-Security',
        value: 'max-age=31536000; includeSubDomains',
      });
    }
    return [
      {
        source: '/(.*)',
        headers: securityHeaders,
      },
    ];
  },
  allowedDevOrigins: ['192.168.0.101'],
};

export default nextConfig;
