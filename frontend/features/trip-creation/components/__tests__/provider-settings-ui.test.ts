import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const sessionState = {
  data: { user: { id: 'user-1', email: 'traveler@example.com' } } as {
    user: { id: string; email: string };
  } | null,
  isPending: false,
};

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: vi.fn(),
    back: vi.fn(),
    replace: vi.fn(),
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
    useSession: () => sessionState,
  },
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-1'),
  clearAuthTokenCache: vi.fn(),
}));

import { ProviderSettingsView } from '../provider-settings-view';

describe('ProviderSettingsView', () => {
  beforeEach(() => {
    sessionState.data = {
      user: { id: 'user-1', email: 'traveler@example.com' },
    };
    sessionState.isPending = false;
  });

  it('renders BYOK settings header and help guide for signed-in users', () => {
    const html = renderToStaticMarkup(
      React.createElement(ProviderSettingsView)
    );
    expect(html).toContain('AI Provider Settings (BYOK)');
    expect(html).toContain('How BYOK &amp; Security Work');
    expect(html).toContain('/my-trips');
  });

  it('renders sign-in prompt for guests instead of BYOK key forms', () => {
    sessionState.data = null;
    const html = renderToStaticMarkup(
      React.createElement(ProviderSettingsView)
    );
    expect(html).toContain('Sign in to manage personal API keys');
    expect(html).toContain('/login?next=%2Fsettings%2Fproviders');
  });
});
