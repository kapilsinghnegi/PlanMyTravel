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
    back: vi.fn(),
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
import GuidePage from '@/app/guide/page';
import robots from '@/app/robots';
import sitemap from '@/app/sitemap';
import { Navbar } from '@/components/layout/navbar';
import { GUIDE_SECTIONS } from '@/components/guide/guide-data';
import { ProviderSettingsView } from '@/features/trip-creation/components/provider-settings-view';
import { TripSidebar } from '@/features/trip-creation/components/trip-sidebar';

describe('Homepage redesign & navigation', () => {
  beforeEach(() => {
    mockUseSession.mockReturnValue({ data: null, isPending: false });
  });

  it('renders unauthenticated homepage with hero CTAs, 4 feature groups, 6-step flow, BYOK, trust, and footer links', () => {
    const html = renderToStaticMarkup(React.createElement(Home));

    // Header navigation & mobile menu accessibility
    expect(html).toContain('aria-label="Primary navigation"');
    expect(html).toContain('href="/#features"');
    expect(html).toContain('href="/#how-it-works"');
    expect(html).toContain('href="/guide"');
    expect(html).toContain('href="/login?next=%2Fmy-trips"');
    expect(html).toContain('href="/trips/new"');
    expect(html).toContain('aria-controls="mobile-nav-menu"');
    expect(html).toContain('aria-expanded="false"');

    // Hero positioning & CTAs
    expect(html).toContain('Your next adventure starts with a');
    expect(html).toContain('Start Planning');
    expect(html).toContain('Explore Features');
    expect(html).toContain('href="#features"');

    // Capabilities & How It Works
    expect(html).toContain('Discover');
    expect(html).toContain('Plan');
    expect(html).toContain('Manage');
    expect(html).toContain('Share');
    expect(html).toContain('STEP 01');
    expect(html).toContain('STEP 06');

    // BYOK & Trust sections
    expect(html).toContain('Your AI keys. Your control.');
    expect(html).toContain('href="/guide#byok"');
    expect(html).toContain('href="/settings/providers"');
    expect(html).toContain('PlanMyTravel does not process payments');
    expect(html).toContain('Ready to plan your next trip?');
    expect(html).toContain('href="/guide#troubleshooting"');

    // Must not advertise live map routing or direct payment checkout
    expect(html).not.toContain('Interactive maps and turn-by-turn');
  });

  it('switches header link to My Trips when authenticated', () => {
    mockUseSession.mockReturnValue({
      data: { user: { id: 'user-1', name: 'Asha', email: 'asha@example.com' } },
      isPending: false,
    });
    const html = renderToStaticMarkup(React.createElement(Navbar));
    expect(html).toContain('href="/my-trips"');
    expect(html).toContain('My Trips');
    expect(html).not.toContain('Sign in');
  });
});

describe('User Guide (/guide), BYOK links, and SEO configuration', () => {
  beforeEach(() => {
    mockUseSession.mockReturnValue({
      data: { user: { id: 'user-1', name: 'Asha', email: 'asha@example.com' } },
      isPending: false,
    });
  });

  it('renders /guide with TOC, all 12 section anchors, mobile jump menu, and official Groq/Tavily links', () => {
    const html = renderToStaticMarkup(React.createElement(GuidePage));

    expect(html).toContain('aria-label="Guide table of contents"');
    expect(html).toContain('aria-controls="mobile-guide-toc"');
    expect(html).toContain('Back to top');

    for (const sec of GUIDE_SECTIONS) {
      expect(html).toContain(`id="${sec.id}"`);
      expect(html).toContain(`href="#${sec.id}"`);
    }

    // Official provider console links & security guidance
    expect(html).toContain('https://console.groq.com/keys');
    expect(html).toContain('https://app.tavily.com/home');
    expect(html).toContain('/settings/providers');
    expect(html).toContain('Provider Priority Rules');
    expect(html).toContain('Important API Key Security Guidance');
  });

  it('links to /guide and /guide#byok from TripSidebar and ProviderSettingsView', () => {
    const sidebarHtml = renderToStaticMarkup(
      React.createElement(TripSidebar, {
        collapsed: false,
        setCollapsed: vi.fn(),
        activeView: 'overview',
        onSelectView: vi.fn(),
        isAuthenticated: true,
        user: { name: 'Asha', email: 'asha@example.com' },
      })
    );
    expect(sidebarHtml).toContain('href="/guide"');
    expect(sidebarHtml).toContain('User Guide');

    const settingsHtml = renderToStaticMarkup(
      React.createElement(ProviderSettingsView)
    );
    expect(settingsHtml).toContain('aria-label="Go back"');
    expect(settingsHtml).toContain('href="/guide#byok"');
    expect(settingsHtml).toContain('BYOK Setup Guide');
  });

  it('exposes only public routes in sitemap and disallows private routes in robots', () => {
    const entries = sitemap();
    const urls = entries.map((e) => e.url);
    expect(urls.some((u) => u.endsWith('/'))).toBe(true);
    expect(urls.some((u) => u.endsWith('/guide'))).toBe(true);
    expect(urls.some((u) => u.includes('/trips'))).toBe(false);
    expect(urls.some((u) => u.includes('/shared'))).toBe(false);

    const robotsConfig = robots();
    const rule = Array.isArray(robotsConfig.rules)
      ? robotsConfig.rules[0]
      : robotsConfig.rules;
    expect(rule.allow).toContain('/');
    expect(rule.allow).toContain('/guide');
    expect(rule.disallow).toContain('/trips');
    expect(rule.disallow).toContain('/my-trips');
    expect(rule.disallow).toContain('/settings');
    expect(rule.disallow).toContain('/shared');
  });
});
