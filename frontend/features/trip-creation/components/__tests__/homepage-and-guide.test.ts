import type { MetadataRoute } from 'next';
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

import HowItWorksPage from '@/app/how-it-works/page';
import Home from '@/app/page';
import robots from '@/app/robots';
import sitemap from '@/app/sitemap';
import { Footer } from '@/components/layout/footer';
import { Navbar } from '@/components/layout/navbar';

describe('Public Homepage, How It Works Guide & Metadata Routes', () => {
  beforeEach(() => {
    mockUseSession.mockReturnValue({ data: null, isPending: false });
  });

  it('renders the public homepage with primary CTAs and How It Works links', () => {
    const html = renderToStaticMarkup(React.createElement(Home));

    expect(html).toContain('PlanMyTravel');
    expect(html).toContain('Travel more.');
    expect(html).toContain('Plan smarter.');
    expect(html).toContain('href="/trips/new"');
    expect(html).toContain('href="/how-it-works"');
    expect(html).toContain('href="/login?next=%2Fmy-trips"');
  });

  it('renders the /how-it-works guide route with all six journey steps', () => {
    const html = renderToStaticMarkup(React.createElement(HowItWorksPage));

    expect(html).toContain('STEP 01');
    expect(html).toContain('STEP 02');
    expect(html).toContain('STEP 03');
    expect(html).toContain('STEP 04');
    expect(html).toContain('STEP 05');
    expect(html).toContain('STEP 06');
    expect(html).toContain('href="/trips/new"');
  });

  it('links to /how-it-works in both Navbar and Footer', () => {
    const navbarHtml = renderToStaticMarkup(React.createElement(Navbar));
    const footerHtml = renderToStaticMarkup(React.createElement(Footer));

    expect(navbarHtml).toContain('href="/how-it-works"');
    expect(navbarHtml).toContain('How it works');
    expect(footerHtml).toContain('href="/how-it-works"');
    expect(footerHtml).toContain('How It Works');
  });

  it('exposes only public routes in sitemap and disallows private routes in robots', () => {
    const entries: MetadataRoute.Sitemap = sitemap();
    const urls: string[] = entries.map(
      (entry: MetadataRoute.Sitemap[number]) => entry.url
    );

    expect(urls.some((url: string) => url.endsWith('/'))).toBe(true);
    expect(urls.some((url: string) => url.endsWith('/how-it-works'))).toBe(true);
    expect(urls.some((url: string) => url.includes('/trips'))).toBe(false);
    expect(urls.some((url: string) => url.includes('/my-trips'))).toBe(false);
    expect(urls.some((url: string) => url.includes('/settings'))).toBe(false);
    expect(urls.some((url: string) => url.includes('/shared'))).toBe(false);

    const robotsConfig: MetadataRoute.Robots = robots();
    const rule = Array.isArray(robotsConfig.rules)
      ? robotsConfig.rules[0]
      : robotsConfig.rules;

    expect(rule.allow).toContain('/');
    expect(rule.allow).toContain('/how-it-works');
    expect(rule.disallow).toContain('/trips');
    expect(rule.disallow).toContain('/my-trips');
    expect(rule.disallow).toContain('/settings');
    expect(rule.disallow).toContain('/shared');
    expect(rule.disallow).toContain('/api');
  });
});
