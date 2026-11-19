import { describe, expect, it } from 'vitest';

import {
  WORKSPACE_VIEWS,
  workspaceHref,
  workspaceViewFromSearch,
} from '../../types';

describe('workspace navigation', () => {
  it('builds a URL for every sidebar section', () => {
    expect(workspaceHref('overview')).toBe('/trip/new');
    expect(workspaceHref('research')).toBe('/trip/new?view=research');
    expect(workspaceHref('attractions')).toBe('/trip/new?view=attractions');
    expect(workspaceHref('itinerary')).toBe('/trip/new?view=itinerary');
    expect(workspaceHref('budget')).toBe('/trip/new?view=budget');
    expect(WORKSPACE_VIEWS).toHaveLength(5);
  });

  it('restores the requested section from the URL', () => {
    expect(workspaceViewFromSearch('?view=attractions')).toBe('attractions');
    expect(workspaceViewFromSearch('?view=budget&from=chat')).toBe('budget');
    expect(workspaceViewFromSearch('')).toBe('overview');
    expect(workspaceViewFromSearch('?view=unknown')).toBe('overview');
  });
});
