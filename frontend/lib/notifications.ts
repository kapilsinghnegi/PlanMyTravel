'use client';

import { toast } from '@/components/ui/toast';
import { userFacingApiError } from '@/features/trip-creation/services/trip-api';

export type NotificationType = 'success' | 'error' | 'warning' | 'info';

export interface NotifyOptions {
  title: string;
  description?: string | null;
  dedupeKey?: string;
  timeout?: number;
}

export interface NotificationEventPayload {
  id?: string;
  type: NotificationType;
  title: string;
  description?: string;
  timeout?: number;
}

export interface NotificationCenter {
  success: (options: NotifyOptions) => string | null;
  error: (options: NotifyOptions) => string | null;
  warning: (options: NotifyOptions) => string | null;
  info: (options: NotifyOptions) => string | null;
  hasNotified: (dedupeKey: string) => boolean;
  clearHistory: () => void;
}

const MAX_DEDUPE_HISTORY = 500;
const INTERNAL_LEAK_RE =
  /\b(groq|tavily|openai|anthropic|sqlalchemy|pydantic|traceback|uvicorn|fastapi|stack\s*trace|exception|keyerror|valueerror|typeerror|attributeerror)\b/i;

export function sanitizeNotificationText(
  raw: string | null | undefined,
  fallback?: string
): string {
  if (!raw || typeof raw !== 'string') {
    return fallback ?? '';
  }
  const firstLine = raw.split(/\r?\n/)[0]?.trim() ?? '';
  if (!firstLine) {
    return fallback ?? '';
  }
  if (
    firstLine.startsWith('{') ||
    firstLine.startsWith('[') ||
    INTERNAL_LEAK_RE.test(firstLine)
  ) {
    return fallback ?? '';
  }
  return firstLine.length > 160 ? `${firstLine.slice(0, 157)}...` : firstLine;
}

export function sanitizeErrorForNotification(
  err: unknown,
  fallback = 'Something went wrong. Please try again.'
): string {
  const safe = userFacingApiError(err);
  return sanitizeNotificationText(safe, fallback) || fallback;
}

export function createNotificationCenter(
  sink?: (payload: NotificationEventPayload) => string
): NotificationCenter {
  const dedupeKeys = new Set<string>();

  const emit = (type: NotificationType, options: NotifyOptions): string | null => {
    const dedupeKey = options.dedupeKey?.trim();
    if (dedupeKey) {
      if (dedupeKeys.has(dedupeKey)) {
        return null;
      }
      if (dedupeKeys.size >= MAX_DEDUPE_HISTORY) {
        const oldest = dedupeKeys.values().next().value;
        if (oldest !== undefined) {
          dedupeKeys.delete(oldest);
        }
      }
      dedupeKeys.add(dedupeKey);
    }

    const title = sanitizeNotificationText(options.title, 'Update');
    const description = options.description
      ? sanitizeNotificationText(options.description)
      : undefined;

    const payload: NotificationEventPayload = {
      type,
      title,
      ...(description ? { description } : {}),
      ...(options.timeout !== undefined ? { timeout: options.timeout } : {}),
    };

    if (sink) {
      return sink(payload);
    }

    return toast.add({
      title: payload.title,
      description: payload.description,
      type: payload.type,
      timeout: payload.timeout,
    });
  };

  return {
    success: (options) => emit('success', options),
    error: (options) => emit('error', options),
    warning: (options) => emit('warning', options),
    info: (options) => emit('info', options),
    hasNotified: (dedupeKey) => dedupeKeys.has(dedupeKey),
    clearHistory: () => {
      dedupeKeys.clear();
    },
  };
}

export const notify: NotificationCenter = createNotificationCenter();
