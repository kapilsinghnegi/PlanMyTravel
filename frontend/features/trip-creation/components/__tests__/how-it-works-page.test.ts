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

import HowItWorksPage from '@/app/how-it-works/page';
import { Footer } from '@/components/layout/footer';

describe('Task 5.12.1 /how-it-works page & footer integration', () => {
  beforeEach(() => {
    mockUseSession.mockReturnValue({ data: null, isPending: false });
  });

  it('renders all 6 stages, external booking clarification, and CTAs without authentication', () => {
    const html = renderToStaticMarkup(React.createElement(HowItWorksPage));

    expect(html).toContain('From an open travel idea to a plan you can trust.');
    expect(html).toContain('Start with Your Travel Idea');
    expect(html).toContain('Research Your Destination');
    expect(html).toContain('Build Your Itinerary');
    expect(html).toContain('Understand Your Budget');
    expect(html).toContain('Review Booking Options');
    expect(html).toContain('Save, Share &amp; Export');

    // Clarifies guest access, citations, sharing/PDF, and external providers
    expect(html).toContain('Begin immediately as a guest');
    expect(html).toContain('Click any [n] citation badge');
    expect(html).toContain('external provider websites');
    expect(html).toContain('revocable read-only share links');
    expect(html).toContain('printable 7-section PDF');

    // Navigation & CTA links
    expect(html).toContain('href="/trips/new"');
    expect(html).toContain('href="/my-trips"');
    expect(html).toContain('href="/settings/providers"');
    expect(html).toContain('href="/how-it-works"');
  });

  it('includes an accessible How It Works link in Footer while preserving existing links', () => {
    const html = renderToStaticMarkup(React.createElement(Footer));

    expect(html).toContain('aria-label="Footer navigation"');
    expect(html).toContain('href="/how-it-works"');
    expect(html).toContain('How It Works');
    expect(html).toContain('href="/trips/new"');
    expect(html).toContain('href="/my-trips"');
    expect(html).toContain('href="/settings/providers"');
    expect(html).toContain('href="/login"');
    expect(html).toContain('href="/register"');
  });
});
