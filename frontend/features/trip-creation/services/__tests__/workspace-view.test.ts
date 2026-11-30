import { describe, expect, it } from 'vitest';

import {
  WORKSPACE_VIEWS,
  workspaceHref,
  workspaceViewFromSearch,
} from '../../types';

describe('workspace navigation', () => {
  it('builds a URL for every sidebar section', () => {
    expect(workspaceHref('overview')).toBe('/trips/new');
    expect(workspaceHref('research')).toBe('/trips/new?view=research');
    expect(workspaceHref('attractions')).toBe('/trips/new?view=attractions');
    expect(workspaceHref('itinerary')).toBe('/trips/new?view=itinerary');
    expect(workspaceHref('budget')).toBe('/trips/new?view=budget');
    expect(workspaceHref('bookings')).toBe('/trips/new?view=bookings');
    expect(WORKSPACE_VIEWS).toHaveLength(6);
  });

  it('restores the requested section from the URL', () => {
    expect(workspaceViewFromSearch('?view=attractions')).toBe('attractions');
    expect(workspaceViewFromSearch('?view=budget&from=chat')).toBe('budget');
    expect(workspaceViewFromSearch('')).toBe('overview');
    expect(workspaceViewFromSearch('?view=unknown')).toBe('overview');
  });
});
