import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

import { resolveRegenerateAction } from '../itinerary-view';

const ITINERARY_VIEW_PATH = path.resolve(__dirname, '../itinerary-view.tsx');

describe('Task P0.8 (F-16) itinerary regeneration & unsaved-edit protection', () => {
  it('starts immediately when idle and there are no pending edits', () => {
    expect(
      resolveRegenerateAction({
        isStartingJob: false,
        isJobRunning: false,
        pendingOpsCount: 0,
      })
    ).toBe('start');
  });

  it('requires confirmation when there are unsaved pending edits', () => {
    expect(
      resolveRegenerateAction({
        isStartingJob: false,
        isJobRunning: false,
        pendingOpsCount: 1,
      })
    ).toBe('confirm');
    expect(
      resolveRegenerateAction({
        isStartingJob: false,
        isJobRunning: false,
        pendingOpsCount: 4,
      })
    ).toBe('confirm');
  });

  it('blocks duplicate or overlapping regeneration while starting or running', () => {
    expect(
      resolveRegenerateAction({
        isStartingJob: true,
        isJobRunning: false,
        pendingOpsCount: 0,
      })
    ).toBe('blocked');
    expect(
      resolveRegenerateAction({
        isStartingJob: false,
        isJobRunning: true,
        pendingOpsCount: 0,
      })
    ).toBe('blocked');
    expect(
      resolveRegenerateAction({
        isStartingJob: true,
        isJobRunning: true,
        pendingOpsCount: 3,
      })
    ).toBe('blocked');
  });

  it('does not eagerly clear active itinerary or pendingOps on regeneration start', () => {
    const source = fs.readFileSync(ITINERARY_VIEW_PATH, 'utf8');
    const startIdx = source.indexOf('const handleStartGeneration = async');
    const clickIdx = source.indexOf('const handleRegenerateClick = () =>');
    expect(startIdx).toBeGreaterThan(-1);
    expect(clickIdx).toBeGreaterThan(startIdx);

    const handleStartBody = source.slice(startIdx, clickIdx);
    expect(handleStartBody).not.toContain('setItinerary(null)');
    expect(handleStartBody).not.toContain('setDraftItinerary(null)');
    expect(handleStartBody).not.toContain('setPendingOps([])');
    expect(handleStartBody).toContain('startingJobRef.current');
    expect(handleStartBody).toContain('ACTIVE_JOB_STATUSES.has(job.status)');
  });

  it('guards polling completion against stale trip switches/unmounts and shows banner over existing itinerary', () => {
    const source = fs.readFileSync(ITINERARY_VIEW_PATH, 'utf8');

    expect(source).toContain('if (!isPolling) return;');
    expect(source).toContain('Regenerating itinerary in background');
    expect(source).toContain('Discard unsaved edits and regenerate?');
    expect(source).toContain('Regenerate anyway');
    expect(source).toContain('setRegenerateConfirmOpen(false)');
    expect(source).toContain('disabled={isStartingJob || isJobRunning}');
  });
});
