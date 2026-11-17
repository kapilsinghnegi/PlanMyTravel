'use client';

import type { TripContext } from '@/features/trip-creation/types';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Calendar, MapPin, Sparkles, X } from 'lucide-react';

interface TripContextPanelProps {
  context: TripContext;
  initialPrompt: string | null;
  onClose: () => void;
}
function formatList(items: string[]): string {
  return items.length > 0 ? items.join(', ') : 'Not specified yet';
}

export function TripContextPanel({
  context,
  initialPrompt,
  onClose,
}: TripContextPanelProps) {
  return (
    <section className="flex h-full flex-col">
      <div className="mt-16 flex shrink-0 items-center justify-between gap-2 px-4 py-4 sm:mt-1">
        <div className="flex items-center gap-2">
          <Sparkles size={16} />
          <h2 className="text-lg font-bold">Trip Overview</h2>
        </div>

        <button
          type="button"
          aria-label="Close trip overview"
          onClick={onClose}
          className="hover:bg-muted rounded-lg p-2 transition-colors"
        >
          <X size={18} />
        </button>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        <Card>
          <CardHeader>
            <CardTitle>Initial trip prompt</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm leading-6">{initialPrompt ?? '—'}</p>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="space-y-4">
            <div className="flex items-start gap-3">
              <MapPin
                size={16}
                className="text-muted-foreground mt-0.5 shrink-0"
              />
              <div>
                <p className="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
                  Destination
                </p>
                <p className="text-sm">
                  {context.destination ?? 'Not specified yet'}
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3">
              <Calendar
                size={16}
                className="text-muted-foreground mt-0.5 shrink-0"
              />
              <div>
                <p className="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
                  Duration
                </p>
                <p className="text-sm">
                  {context.duration ?? 'Not specified yet'}
                </p>
              </div>
            </div>

            <div>
              <p className="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
                Interests
              </p>
              <p className="text-sm">{formatList(context.interests)}</p>
            </div>

            <div>
              <p className="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
                Planning status
              </p>
              <div className="mt-1 flex items-center gap-2">
                <Badge variant="outline">
                  {context.status.charAt(0).toUpperCase() +
                    context.status.slice(1)}
                </Badge>
                <p className="text-muted-foreground text-xs">
                  Details are still being collected through conversation.
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="border-border shrink-0 border-t p-4.5">
        <p className="text-muted-foreground text-xs">
          Guest session — conversation is not permanently saved.
        </p>
      </div>
    </section>
  );
}
