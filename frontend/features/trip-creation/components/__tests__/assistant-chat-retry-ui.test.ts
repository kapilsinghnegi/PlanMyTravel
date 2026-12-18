import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { AssistantChat } from '../assistant-chat';
import { emptyProfile } from '../../types/trip-profile';
import type { ResearchState } from '../../types';

const EMPTY_RESEARCH: ResearchState = { job: null, result: null };

describe('AssistantChat retry and error alert UI', () => {
  it('renders Try again action when error and onRetry are provided', () => {
    const html = renderToStaticMarkup(
      React.createElement(AssistantChat, {
        messages: [
          {
            id: 'm1',
            role: 'assistant',
            content: 'Where would you like to travel?',
            createdAt: new Date(),
          },
        ],
        isSending: false,
        inputValue: '',
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        currentQuestion: null,
        collectionStatus: 'collecting',
        profile: emptyProfile(),
        error: 'The assistant could not respond. Please try again.',
        onRetry: vi.fn(),
        aiNotice: null,
        research: EMPTY_RESEARCH,
      })
    );

    expect(html).toContain('We hit a snag');
    expect(html).toContain('The assistant could not respond. Please try again.');
    expect(html).toContain('Try again');
  });

  it('omits Try again action when error is set without onRetry', () => {
    const html = renderToStaticMarkup(
      React.createElement(AssistantChat, {
        messages: [
          {
            id: 'm1',
            role: 'assistant',
            content: 'Where would you like to travel?',
            createdAt: new Date(),
          },
        ],
        isSending: false,
        inputValue: '',
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        currentQuestion: null,
        collectionStatus: 'collecting',
        profile: emptyProfile(),
        error: 'Some non-retryable error.',
        aiNotice: null,
        research: EMPTY_RESEARCH,
      })
    );

    expect(html).toContain('We hit a snag');
    expect(html).toContain('Some non-retryable error.');
    expect(html).not.toContain('Try again');
  });

  it('hides error alert and retry button when there is no active error', () => {
    const html = renderToStaticMarkup(
      React.createElement(AssistantChat, {
        messages: [
          {
            id: 'm1',
            role: 'assistant',
            content: 'Saved your destination.',
            createdAt: new Date(),
          },
        ],
        isSending: false,
        inputValue: '',
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        currentQuestion: null,
        collectionStatus: 'collecting',
        profile: emptyProfile(),
        error: null,
        aiNotice: null,
        research: EMPTY_RESEARCH,
      })
    );

    expect(html).not.toContain('We hit a snag');
    expect(html).not.toContain('Try again');
    expect(html).toContain('Saved your destination.');
  });
});
