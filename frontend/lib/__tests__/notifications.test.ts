import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  createNotificationCenter,
  sanitizeErrorForNotification,
  sanitizeNotificationText,
  type NotificationEventPayload,
} from '../notifications';
import { TripApiError } from '@/features/trip-creation/services/trip-api';

describe('centralized notifications utility', () => {
  it('dispatches typed notifications with title and optional description', () => {
    const events: NotificationEventPayload[] = [];
    const center = createNotificationCenter((payload) => {
      events.push(payload);
      return `id-${events.length}`;
    });

    center.success({
      title: 'Research completed successfully',
      description: '4 attractions discovered.',
      dedupeKey: 'res-1',
    });
    center.error({ title: 'Could not save version', dedupeKey: 'err-1' });
    center.warning({ title: 'Partial results', dedupeKey: 'warn-1' });
    center.info({ title: 'Research has started', dedupeKey: 'info-1' });

    expect(events).toEqual([
      {
        type: 'success',
        title: 'Research completed successfully',
        description: '4 attractions discovered.',
      },
      { type: 'error', title: 'Could not save version' },
      { type: 'warning', title: 'Partial results' },
      { type: 'info', title: 'Research has started' },
    ]);
  });

  it('deduplicates repeated events by dedupeKey while allowing distinct operation keys', () => {
    const events: NotificationEventPayload[] = [];
    const center = createNotificationCenter((payload) => {
      events.push(payload);
      return `id-${events.length}`;
    });

    expect(
      center.success({
        title: 'Your itinerary is ready',
        dedupeKey: 'itinerary:gen-done:job-1',
      })
    ).toBe('id-1');
    expect(
      center.success({
        title: 'Your itinerary is ready',
        dedupeKey: 'itinerary:gen-done:job-1',
      })
    ).toBeNull();
    expect(
      center.success({
        title: 'Your itinerary is ready',
        dedupeKey: 'itinerary:gen-done:job-2',
      })
    ).toBe('id-2');

    expect(events).toHaveLength(2);
    expect(center.hasNotified('itinerary:gen-done:job-1')).toBe(true);
    expect(center.hasNotified('itinerary:gen-done:job-2')).toBe(true);
  });

  it('sanitizes internal errors, provider names, stack traces, and raw JSON', () => {
    expect(
      sanitizeNotificationText(
        'Groq rate limit Traceback (most recent call last)',
        'Please try again shortly.'
      )
    ).toBe('Please try again shortly.');

    expect(
      sanitizeNotificationText('{"detail":"raw"}', 'Something went wrong.')
    ).toBe('Something went wrong.');

    const err = new TripApiError(
      'sqlalchemy.exc.OperationalError: connection closed',
      500,
      'database_error'
    );
    expect(sanitizeErrorForNotification(err)).toBe(
      'The service is temporarily unavailable. Please try again shortly.'
    );
  });

  it('mounts a single shadcn Toaster in RootLayout without sonner', () => {
    const layoutSource = readFileSync(
      join(process.cwd(), 'app', 'layout.tsx'),
      'utf8'
    );
    expect(layoutSource).toContain("from '@/components/ui/toast'");
    expect(layoutSource).toContain('<Toaster>');
    expect(layoutSource).not.toContain('sonner');
  });
});
