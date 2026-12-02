import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockUseSession = vi.fn();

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

vi.mock('next/image', () => ({
  default: ({
    src,
    alt,
    ...rest
  }: {
    src: string;
    alt: string;
    fill?: boolean;
    priority?: boolean;
    [key: string]: unknown;
  }) => {
    const imgProps = { ...rest };
    delete imgProps.fill;
    delete imgProps.priority;
    return React.createElement('img', { src, alt, ...imgProps });
  },
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
  }),
}));

vi.mock('next-themes', () => ({
  useTheme: () => ({
    theme: 'light',
    resolvedTheme: 'light',
    setTheme: vi.fn(),
  }),
}));

vi.mock('@/lib/auth/client', () => ({
  authClient: {
    useSession: () => mockUseSession(),
  },
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-1'),
  clearAuthTokenCache: vi.fn(),
}));

import Home from '@/app/page';
import { Navbar } from '@/components/layout/navbar';

describe('Task 5.12 Public Landing Page Readiness', () => {
  beforeEach(() => {
    mockUseSession.mockReturnValue({ data: null, isPending: false });
  });

  it('renders complete editorial & SaaS sections, genuine InlineCitation triggers, and valid links', () => {
    const html = renderToStaticMarkup(React.createElement(Home));

    // Accessible navigation landmarks & mobile controls
    expect(html).toContain('aria-label="Primary navigation"');
    expect(html).toContain('aria-controls="mobile-nav-menu"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('href="/#product-preview"');
    expect(html).toContain('href="/how-it-works"');
    expect(html).toContain('href="/#features"');
    expect(html).toContain('href="/#research-trust"');

    // Hero value proposition, starter chips & real routes
    expect(html).toContain('Travel more.');
    expect(html).toContain('Plan smarter.');
    expect(html).toContain('Where would you love to go?');
    expect(html).toContain('Kyoto · 5 days · Food &amp; temples');
    expect(html).toContain('href="/trips/new"');
    expect(html).toContain('href="/login?next=%2Fmy-trips"');

    // Interactive workspace preview & genuine InlineCitation triggers
    expect(html).toContain('role="tablist"');
    expect(html).toContain('Fushimi Inari Taisha');
    expect(html).toContain('Gion Boutique Machiya');
    expect(html).toContain(
      'aria-label="View citation [1]: Japan National Tourism Organization — Kyoto Guide"'
    );

    // Features, Evidence Transparency & Final CTA
    expect(html).toContain('Curated places &amp; dining');
    expect(html).toContain('Geography-aware itineraries');
    expect(html).toContain('Multi-currency FX budgets');
    expect(html).toContain('Booking readiness hygiene');
    expect(html).toContain('Read-only shares &amp; PDF briefs');
    expect(html).toContain('Guest access &amp; BYOK keys');
    expect(html).toContain('A planning assistant, not a booking marketplace.');
    expect(html).toContain('href="/settings/providers"');

    // Footer links & honest disclaimer
    expect(html).toContain('href="/my-trips"');
    expect(html).toContain('href="/login"');
    expect(html).toContain('href="/register"');
    expect(html).toContain(
      'external provider websites handle all bookings, live availability, and payments.'
    );
  });

  it('switches navbar Sign in link to My Trips when signed in', () => {
    mockUseSession.mockReturnValue({
      data: { user: { id: 'u-1', email: 'traveller@example.com' } },
      isPending: false,
    });
    const html = renderToStaticMarkup(React.createElement(Navbar));
    expect(html).toContain('My Trips');
    expect(html).toContain('href="/my-trips"');
    expect(html).not.toContain('Sign in');
  });
});
