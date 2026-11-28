import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/client', () => ({
  getAuthenticatedBearerToken: vi.fn().mockResolvedValue('jwt-token-byok'),
  clearAuthTokenCache: vi.fn(),
}));

import {
  deleteProviderKey,
  getProviderSettings,
  saveProviderKey,
  TripApiError,
  userFacingApiError,
  validateProviderKey,
} from '../trip-api';

describe('BYOK provider settings API client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('fetches masked provider settings with authenticated bearer token', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue({ providers: [] }),
      })
    );

    const res = await getProviderSettings();
    expect(res.providers).toEqual([]);
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/settings/providers'),
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({
          Authorization: 'Bearer jwt-token-byok',
        }),
      })
    );
  });

  it('saves, validates, and deletes keys on the provider endpoints', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue({
          provider: 'groq',
          configured: true,
          masked_key: 'gsk_••••••••1234',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue({
          provider: 'groq',
          valid: true,
          status: 'valid',
          message: 'Groq API key verified.',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: vi.fn().mockResolvedValue({
          provider: 'groq',
          deleted: true,
          credential_source: 'admin',
          admin_fallback_available: true,
        }),
      });
    vi.stubGlobal('fetch', fetchMock);

    const saved = await saveProviderKey('groq', {
      api_key: 'gsk_test_123456781234',
      verify: true,
    });
    expect(saved.masked_key).toBe('gsk_••••••••1234');
    const firstCallInit = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(firstCallInit.body))).toEqual({
      api_key: 'gsk_test_123456781234',
      verify: true,
    });

    const validated = await validateProviderKey('groq', {
      api_key: 'gsk_test_123456781234',
    });
    expect(validated.valid).toBe(true);

    const deleted = await deleteProviderKey('groq');
    expect(deleted.deleted).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('maps BYOK error codes cleanly via userFacingApiError', () => {
    const invalidMsg = userFacingApiError(
      new TripApiError('rejected', 400, 'invalid_provider_key')
    );
    expect(invalidMsg).toContain('rejected by the provider');

    const groqMsg = userFacingApiError(
      new TripApiError('auth', 502, 'user_groq_auth_failed')
    );
    expect(groqMsg).toContain('AI Provider Settings');
  });
});
