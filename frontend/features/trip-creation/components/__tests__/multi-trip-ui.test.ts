import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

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

import { MyTripsDashboard } from '../my-trips-dashboard';
import { TripSidebar } from '../trip-sidebar';
import type { TripListResult, TripSummary } from '../../types';

function makeTrip(overrides: Partial<TripSummary> = {}): TripSummary {
  return {
    id: 'trip-1',
    guestSessionId: 'guest-1',
    displayName: 'Mumbai to Delhi',
    status: 'confirmed',
    lifecycleStatus: 'active',
    departureLocation: 'Mumbai',
    destination: 'Delhi',
    travelDatesLabel: '10 Dec 2026 – 14 Dec 2026',
    durationDays: 5,
    travellers: 2,
    budgetLabel: '₹35,000 total',
    destinationImageUrl: null,
    hasResearch: true,
    hasItinerary: true,
    finalizedVersionNumber: 2,
    createdAt: '2026-11-20T10:00:00Z',
    updatedAt: '2026-11-25T10:00:00Z',
    ...overrides,
  };
}

describe('multi-trip dashboard and sidebar UI', () => {
  it('renders hybrid My Trips layout with active cards and compact older list', () => {
    const data: TripListResult = {
      trips: [
        makeTrip({
          id: 'trip-active-1',
          displayName: 'Mumbai to Delhi',
          lifecycleStatus: 'active',
        }),
        makeTrip({
          id: 'trip-completed-1',
          displayName: 'Pune to Goa',
          lifecycleStatus: 'completed',
          hasResearch: false,
          hasItinerary: true,
          finalizedVersionNumber: 1,
        }),
        makeTrip({
          id: 'trip-archived-1',
          displayName: 'Untitled draft trip',
          departureLocation: null,
          destination: null,
          lifecycleStatus: 'archived',
          hasResearch: false,
          hasItinerary: false,
          finalizedVersionNumber: null,
        }),
      ],
      total: 3,
      activeCount: 1,
      olderCount: 2,
    };

    const html = renderToStaticMarkup(
      React.createElement(MyTripsDashboard, { initialData: data })
    );

    expect(html).toContain('Active trips (1)');
    expect(html).toContain('Older &amp; completed trips (2)');
    expect(html).toContain('Mumbai to Delhi');
    expect(html).toContain('Pune to Goa');
    expect(html).toContain('Untitled draft trip');
    expect(html).toContain('/trips/trip-active-1/assistant');
    expect(html).toContain('Finalized v2');
    expect(html).toContain('Completed');
    expect(html).toContain('Archived');
  });

  it('renders empty state cleanly when user has no trips yet', () => {
    const html = renderToStaticMarkup(
      React.createElement(MyTripsDashboard, {
        initialData: { trips: [], total: 0, activeCount: 0, olderCount: 0 },
      })
    );

    expect(html).toContain('No trips yet');
    expect(html).toContain('Plan your first trip');
  });

  it('renders expanded sidebar with My Trips link, trip switcher, 5 workspace items, Settings and Account', () => {
    const html = renderToStaticMarkup(
      React.createElement(TripSidebar, {
        collapsed: false,
        setCollapsed: vi.fn(),
        activeView: 'research',
        onSelectView: vi.fn(),
        currentTripId: 'trip-1',
        currentTripName: 'Mumbai to Delhi',
        currentTripLifecycle: 'active',
        trips: [makeTrip({ id: 'trip-1', displayName: 'Mumbai to Delhi' })],
        onSelectTrip: vi.fn(),
        onCreateTrip: vi.fn(),
        onSignOut: vi.fn(),
      })
    );

    expect(html).toContain('>My Trips<');
    expect(html).toContain('Mumbai to Delhi');
    expect(html).toContain('Assistant');
    expect(html).toContain('Research');
    expect(html).toContain('Attractions');
    expect(html).toContain('Itinerary');
    expect(html).toContain('Budget');
    expect(html).toContain('/trips/trip-1/assistant');
    expect(html).toContain('/trips/trip-1/research');
    expect(html).toContain('/trips/trip-1/attractions');
    expect(html).toContain('/trips/trip-1/itinerary');
    expect(html).toContain('/trips/trip-1/budget');
    expect(html).toContain('Settings');
    expect(html).toContain('Account');
  });

  it('hides permanent My Trips link in collapsed workspace sidebar while keeping switcher, sections, Settings and Account', () => {
    const html = renderToStaticMarkup(
      React.createElement(TripSidebar, {
        collapsed: true,
        setCollapsed: vi.fn(),
        activeView: 'overview',
        onSelectView: vi.fn(),
        currentTripId: 'trip-1',
        currentTripName: 'Mumbai to Delhi',
        currentTripLifecycle: 'active',
        trips: [makeTrip({ id: 'trip-1', displayName: 'Mumbai to Delhi' })],
        onSelectTrip: vi.fn(),
        onCreateTrip: vi.fn(),
        onSignOut: vi.fn(),
      })
    );

    expect(html).not.toContain('>My Trips<');
    expect(html).toContain('Switch trip: Mumbai to Delhi');
    expect(html).toContain('/trips/trip-1/assistant');
    expect(html).toContain('/trips/trip-1/budget');
    expect(html).toContain('aria-label="Settings"');
    expect(html).toContain('aria-label="Account"');
  });
});
