'use client';

import { useState } from 'react';
import type React from 'react';
import type {
  BudgetValue,
  TripProfile,
  TripProfileFieldName,
} from '@/features/trip-creation/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Separator } from '@/components/ui/separator';
import { Textarea } from '@/components/ui/textarea';
import { formatBudget } from '@/features/trip-creation/services/trip-mapping';

import {
  MapPin,
  Sparkles,
  Wallet,
  Users,
  Check,
  X,
  CalendarClock,
  CalendarDays,
  Heart,
  Hotel,
  ClipboardList,
  PlaneTakeoff,
  Route,
} from 'lucide-react';

interface TripContextPanelProps {
  profile: TripProfile;
  initialPrompt: string | null;
  onClose: () => void;
  onUpdate: (name: TripProfileFieldName, value: unknown) => void;
  editField: TripProfileFieldName | null;
  setEditField: (name: TripProfileFieldName | null) => void;
}

function statusBadge(status: string) {
  const variants: Record<string, string> = {
    known: 'bg-primary/10 text-primary border-primary/20',
    inferred: 'bg-secondary/10 text-secondary border-secondary/20',
    unknown: 'bg-muted text-muted-foreground border-muted',
    confirmed: 'bg-accent-soft text-accent border-accent/20',
  };
  return variants[status] || variants.unknown;
}

function statusLabel(status: string): string {
  const labels: Record<string, string> = {
    known: 'Known',
    inferred: 'Inferred',
    unknown: 'Not specified',
    confirmed: 'Confirmed',
  };
  return labels[status] || 'Not specified';
}

function formatValue(
  name: TripProfileFieldName,
  field: TripProfile[TripProfileFieldName]
): string {
  const value = field.value;
  if (value == null) {
    return 'Not specified yet';
  }
  switch (name) {
    case 'travellers':
      return `${value} traveller${value === 1 ? '' : 's'}`;
    case 'budget':
      return formatBudget(value as BudgetValue);
    case 'interests':
    case 'specialRequirements': {
      const arr = value as string[];
      return arr.length > 0 ? arr.join(', ') : 'None';
    }
    default:
      return String(value);
  }
}

export function editPrefill(
  field: TripProfile[TripProfileFieldName],
  formatted: string
): string {
  const value = field.value;
  if (value == null) return '';
  if (Array.isArray(value)) {
    return value.length > 0 ? value.join(', ') : '';
  }
  if (formatted === 'None' || formatted === 'Not specified yet') return '';
  return formatted;
}

function fieldIcon(name: TripProfileFieldName): React.ElementType {
  const icons: Record<TripProfileFieldName, React.ElementType> = {
    destination: MapPin,
    duration: CalendarClock,
    travelDates: CalendarDays,
    departureLocation: PlaneTakeoff,
    travellers: Users,
    budget: Wallet,
    interests: Heart,
    travelStyle: Route,
    accommodationPreference: Hotel,
    specialRequirements: ClipboardList,
  };
  return icons[name];
}

export function TripContextPanel({
  profile,
  initialPrompt,
  onClose,
  onUpdate,
  editField,
  setEditField,
}: TripContextPanelProps) {
  const [editValues, setEditValues] = useState<
    Partial<Record<TripProfileFieldName, string>>
  >({});

  const fields: TripProfileFieldName[] = [
    'destination',
    'duration',
    'travelDates',
    'departureLocation',
    'travellers',
    'budget',
    'interests',
    'travelStyle',
    'accommodationPreference',
    'specialRequirements',
  ];

  const isEditing = (name: TripProfileFieldName) => editField === name;

  function handleSave(name: TripProfileFieldName) {
    const raw = editValues[name] ?? '';
    const trimmed = raw.trim();
    if (!trimmed) {
      onUpdate(name, null);
      setEditField(null);
      setEditValues({});
      return;
    }
    onUpdate(name, trimmed);
    setEditField(null);
    setEditValues({});
  }

  function handleCancel(name: TripProfileFieldName) {
    setEditValues((prev) => {
      const next = { ...prev };
      delete next[name];
      return next;
    });
    setEditField(null);
  }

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
          <CardContent className="space-y-3">
            {fields.map((name) => {
              const field = profile[name];
              const editing = isEditing(name);
              const currentValue = editValues[name] ?? formatValue(name, field);
              const Icon = fieldIcon(name);

              return (
                <div key={name} className="flex items-start gap-3">
                  <div className="bg-accent-soft text-accent mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full">
                    <Icon
                      size={14}
                      className="text-muted-foreground shrink-0"
                    />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="mb-0.5 flex items-center justify-between gap-2">
                      <p className="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
                        {name.charAt(0).toUpperCase() +
                          name.slice(1).replace(/([A-Z])/g, ' $1')}
                      </p>
                      <Badge
                        variant="outline"
                        className={statusBadge(field.status)}
                      >
                        {statusLabel(field.status)}
                      </Badge>
                    </div>
                    {editing ? (
                      <div className="flex min-w-0 items-center gap-1.5">
                        {name === 'interests' ||
                        name === 'specialRequirements' ? (
                          <Textarea
                            value={currentValue}
                            onChange={(e) =>
                              setEditValues({
                                ...editValues,
                                [name]: e.target.value,
                              })
                            }
                            onKeyDown={(e) => {
                              if (e.key === 'Escape') {
                                e.preventDefault();
                                handleCancel(name);
                              }
                            }}
                            rows={2}
                            className="min-h-[60px] min-w-0 flex-1 text-sm"
                            autoFocus
                          />
                        ) : (
                          <Input
                            type="text"
                            value={currentValue}
                            onChange={(e) =>
                              setEditValues({
                                ...editValues,
                                [name]: e.target.value,
                              })
                            }
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                handleSave(name);
                              } else if (e.key === 'Escape') {
                                e.preventDefault();
                                handleCancel(name);
                              }
                            }}
                            className="min-w-0 flex-1 text-sm"
                            autoFocus
                          />
                        )}
                        <div className="flex shrink-0 items-center gap-1">
                          <Button
                            type="button"
                            size="icon-sm"
                            aria-label={`Save ${name}`}
                            title="Save"
                            onClick={() => handleSave(name)}
                          >
                            <Check size={14} />
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            size="icon-sm"
                            aria-label={`Cancel editing ${name}`}
                            title="Cancel"
                            onClick={() => handleCancel(name)}
                          >
                            <X size={14} />
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex min-w-0 items-center justify-between gap-2">
                        <p className="min-w-0 flex-1 truncate text-sm">
                          {currentValue}
                        </p>
                        <button
                          type="button"
                          aria-label={`Edit ${name}`}
                          onClick={() => {
                            setEditValues({
                              ...editValues,
                              [name]: editPrefill(field, currentValue),
                            });
                            setEditField(name);
                          }}
                          className="text-muted-foreground hover:text-accent shrink-0 text-xs underline-offset-4 hover:underline"
                        >
                          Edit
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </CardContent>
        </Card>

        <Separator className="my-2" />

        <div className="space-y-1">
          <p className="text-muted-foreground text-xs font-semibold tracking-wider uppercase">
            Collection status
          </p>
          <p className="text-muted-foreground text-sm">
            Details are collected through conversation. Edit any field above to
            update your preferences.
          </p>
        </div>
      </div>

      <div className="border-border shrink-0 border-t p-4.5">
        <p className="text-muted-foreground text-xs">
          Guest session — your trip is saved for this browser session.
        </p>
      </div>
    </section>
  );
}
