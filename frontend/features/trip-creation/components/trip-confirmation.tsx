'use client';

import { Check, Pencil } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Separator } from '@/components/ui/separator';
import { formatBudget } from '@/features/trip-creation/services/trip-mapping';
import type { TripProfile } from '@/features/trip-creation/types';

interface TripConfirmationProps {
  profile: TripProfile;
  onConfirm: () => void;
  onChange: () => void;
  disabled?: boolean;
}

function essentialRows(profile: TripProfile): Array<[string, string]> {
  const budget = profile.budget.value;
  const rows: Array<[string, string | null]> = [
    ['Destination', profile.destination.value],
    ['Duration', profile.duration.value],
    ['Travel dates', profile.travelDates.value],
    ['Departing from', profile.departureLocation.value],
    [
      'Travellers',
      profile.travellers.value
        ? `${profile.travellers.value} traveller${
            profile.travellers.value === 1 ? '' : 's'
          }`
        : null,
    ],
    ['Budget', budget ? formatBudget(budget) : null],
  ];
  return rows
    .filter((row): row is [string, string] => Boolean(row[1]))
    .map(([label, value]) => [label, value] as [string, string]);
}

export function TripConfirmation({
  profile,
  onConfirm,
  onChange,
  disabled,
}: TripConfirmationProps) {
  const rows = essentialRows(profile);

  return (
    <Card className="w-full max-w-xl">
      <CardHeader>
        <CardTitle>Please confirm your trip details</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          {rows.map(([label, value]) => (
            <div key={label} className="min-w-0">
              <dt className="text-muted-foreground text-xs">{label}</dt>
              <dd className="truncate font-medium first-letter:uppercase">
                {value}
              </dd>
            </div>
          ))}
        </dl>
        <Separator />
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            onClick={onConfirm}
            disabled={disabled}
            className="flex-1 gap-2"
          >
            <Check />
            Yes, that&apos;s right
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={onChange}
            disabled={disabled}
            className="flex-1 gap-2"
          >
            <Pencil />I want to change something
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
