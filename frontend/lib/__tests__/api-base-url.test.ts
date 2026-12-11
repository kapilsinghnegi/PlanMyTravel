import { describe, expect, it } from 'vitest';

import { normalizeApiServerUrl, resolveApiBaseUrl } from '../api-base-url';

describe('resolveApiBaseUrl', () => {
  it('uses the relative production proxy path when unset in production', () => {
    expect(resolveApiBaseUrl(undefined, 'production')).toBe('/api/v1');
    expect(resolveApiBaseUrl('', 'production')).toBe('/api/v1');
    expect(resolveApiBaseUrl('   ', 'production')).toBe('/api/v1');
  });

  it('falls back to the local backend outside production', () => {
    expect(resolveApiBaseUrl(undefined, 'development')).toBe(
      'http://localhost:8000/api/v1'
    );
    expect(resolveApiBaseUrl(undefined, undefined)).toBe(
      'http://localhost:8000/api/v1'
    );
  });

  it('honors an explicit value and strips trailing slashes', () => {
    expect(resolveApiBaseUrl('/api/v1/', 'production')).toBe('/api/v1');
    expect(resolveApiBaseUrl('/api/v1///', 'production')).toBe('/api/v1');
    expect(
      resolveApiBaseUrl('  http://localhost:8000/api/v1/  ', 'development')
    ).toBe('http://localhost:8000/api/v1');
    expect(
      resolveApiBaseUrl('https://example.onrender.com/api/v1', 'production')
    ).toBe('https://example.onrender.com/api/v1');
  });
});

describe('normalizeApiServerUrl', () => {
  it('accepts absolute URLs ending in /api/v1 and strips trailing slashes', () => {
    expect(
      normalizeApiServerUrl('https://svc-example.onrender.com/api/v1')
    ).toBe('https://svc-example.onrender.com/api/v1');
    expect(
      normalizeApiServerUrl('https://svc-example.onrender.com/api/v1/')
    ).toBe('https://svc-example.onrender.com/api/v1');
    expect(normalizeApiServerUrl('http://localhost:8000/api/v1')).toBe(
      'http://localhost:8000/api/v1'
    );
  });

  it('fails clearly when missing', () => {
    expect(() => normalizeApiServerUrl(undefined)).toThrow(
      /API_SERVER_URL is required/
    );
    expect(() => normalizeApiServerUrl('')).toThrow(
      /API_SERVER_URL is required/
    );
    expect(() => normalizeApiServerUrl('   ')).toThrow(
      /API_SERVER_URL is required/
    );
  });

  it('fails clearly for malformed or unsafe values', () => {
    expect(() => normalizeApiServerUrl('not-a-url')).toThrow(
      /API_SERVER_URL must be a valid absolute/
    );
    expect(() => normalizeApiServerUrl('/api/v1')).toThrow(
      /API_SERVER_URL must be a valid absolute/
    );
    expect(() => normalizeApiServerUrl('ftp://example.com/api/v1')).toThrow(
      /must use http or https/
    );
    expect(() => normalizeApiServerUrl('https://example.com')).toThrow(
      /must include the \/api\/v1 prefix/
    );
    expect(() =>
      normalizeApiServerUrl('https://example.com/api/v1?token=secret')
    ).toThrow(/must not contain a query string or fragment/);
  });
});
