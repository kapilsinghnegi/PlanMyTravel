'use client';

import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import type {
  ActivityType,
  ItineraryActivity,
  ItineraryDay,
} from '@/features/trip-creation/types/itinerary';

export interface ActivityFormPayload {
  title: string;
  activity_type: ActivityType;
  start_time: string | null;
  end_time: string | null;
  location_name: string | null;
  location_address: string | null;
  latitude: number | null;
  longitude: number | null;
  cost_amount: number | null;
  currency: string;
  description: string | null;
  is_must_visit: boolean;
  target_day_number: number;
}

interface ActivityEditorDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: 'create' | 'edit';
  activity: ItineraryActivity | null;
  currentDayNumber: number;
  days: ItineraryDay[];
  defaultCurrency: string;
  isSaving: boolean;
  onSave: (payload: ActivityFormPayload) => Promise<void>;
}

const ACTIVITY_TYPES: Array<{ value: ActivityType; label: string }> = [
  { value: 'attraction', label: 'Attraction' },
  { value: 'meal', label: 'Dining / Meal' },
  { value: 'transport', label: 'Transit / Transport' },
  { value: 'lodging', label: 'Lodging / Check-in' },
  { value: 'activity', label: 'Activity / Experience' },
  { value: 'relaxation', label: 'Leisure / Free Time' },
  { value: 'custom', label: 'Custom Stop' },
];

function ActivityEditorForm({
  mode,
  activity,
  currentDayNumber,
  days,
  defaultCurrency,
  isSaving,
  onCancel,
  onSave,
}: Omit<ActivityEditorDialogProps, 'open' | 'onOpenChange'> & {
  onCancel: () => void;
}) {
  const isEdit = mode === 'edit' && activity !== null;
  const [title, setTitle] = useState(isEdit ? activity.title : '');
  const [activityType, setActivityType] = useState<ActivityType>(
    isEdit ? activity.activityType : 'custom'
  );
  const [startTime, setStartTime] = useState(
    isEdit ? (activity.startTime ?? '') : '10:00'
  );
  const [endTime, setEndTime] = useState(
    isEdit ? (activity.endTime ?? '') : '11:30'
  );
  const [locationName, setLocationName] = useState(
    isEdit ? (activity.locationName ?? '') : ''
  );
  const [locationAddress, setLocationAddress] = useState(
    isEdit ? (activity.locationAddress ?? '') : ''
  );
  const [latitudeText, setLatitudeText] = useState(
    isEdit && activity.latitude != null ? String(activity.latitude) : ''
  );
  const [longitudeText, setLongitudeText] = useState(
    isEdit && activity.longitude != null ? String(activity.longitude) : ''
  );
  const [coordError, setCoordError] = useState<string | null>(null);
  const [costAmount, setCostAmount] = useState(
    isEdit && activity.costAmount != null ? String(activity.costAmount) : ''
  );
  const [currency] = useState(
    isEdit ? activity.currency || defaultCurrency || 'USD' : defaultCurrency || 'USD'
  );
  const [description, setDescription] = useState(
    isEdit ? (activity.description ?? '') : ''
  );
  const [isMustVisit, setIsMustVisit] = useState(
    isEdit ? Boolean(activity.isMustVisit) : false
  );
  const [targetDayNumber, setTargetDayNumber] = useState(currentDayNumber);

  const handleSubmit = async () => {
    const trimmedTitle = title.trim();
    if (!trimmedTitle) return;
    const rawLat = latitudeText.trim();
    const rawLon = longitudeText.trim();
    let parsedLat: number | null = null;
    let parsedLon: number | null = null;
    if (rawLat !== '' || rawLon !== '') {
      if (rawLat === '' || rawLon === '') {
        setCoordError('Enter both latitude and longitude, or leave both blank.');
        return;
      }
      const latNum = Number(rawLat);
      const lonNum = Number(rawLon);
      if (
        !Number.isFinite(latNum) ||
        !Number.isFinite(lonNum) ||
        latNum < -90 ||
        latNum > 90 ||
        lonNum < -180 ||
        lonNum > 180 ||
        (latNum === 0 && lonNum === 0)
      ) {
        setCoordError(
          'Coordinates must be finite lat (-90..90) and lon (-180..180), not (0, 0).'
        );
        return;
      }
      parsedLat = latNum;
      parsedLon = lonNum;
    }
    setCoordError(null);
    const parsedCost =
      costAmount.trim() === '' ? null : Number.parseFloat(costAmount.trim());
    await onSave({
      title: trimmedTitle,
      activity_type: activityType,
      start_time: startTime.trim() || null,
      end_time: endTime.trim() || null,
      location_name: locationName.trim() || null,
      location_address: locationAddress.trim() || null,
      latitude: parsedLat,
      longitude: parsedLon,
      cost_amount:
        parsedCost !== null && !Number.isNaN(parsedCost) ? parsedCost : null,
      currency,
      description: description.trim() || null,
      is_must_visit: isMustVisit,
      target_day_number: targetDayNumber,
    });
  };

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {mode === 'create'
            ? `Add activity to Day ${currentDayNumber}`
            : 'Edit activity'}
        </DialogTitle>
      </DialogHeader>

      <div className="flex flex-col gap-3 py-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="activity-title" className="text-xs font-medium">
            Title
          </label>
          <Input
            id="activity-title"
            placeholder="e.g. Tsukiji Outer Market Food Walk"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-1">
            <label htmlFor="activity-type" className="text-xs font-medium">
              Type
            </label>
            <select
              id="activity-type"
              value={activityType}
              onChange={(e) => setActivityType(e.target.value as ActivityType)}
              className="border-input bg-background text-foreground h-9 w-full min-w-0 truncate rounded-md border px-2.5 text-sm"
            >
              {ACTIVITY_TYPES.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          {days.length > 1 && (
            <div className="flex min-w-0 flex-col gap-1">
              <label htmlFor="activity-day" className="text-xs font-medium">
                Day
              </label>
              <select
                id="activity-day"
                value={targetDayNumber}
                onChange={(e) =>
                  setTargetDayNumber(Number.parseInt(e.target.value, 10))
                }
                className="border-input bg-background text-foreground h-9 w-full min-w-0 truncate rounded-md border px-2.5 text-sm"
              >
                {days.map((d) => (
                  <option key={d.id} value={d.dayNumber}>
                    Day {d.dayNumber}: {d.title}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="activity-start" className="text-xs font-medium">
              Start time (HH:MM)
            </label>
            <Input
              id="activity-start"
              placeholder="09:00"
              value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="activity-end" className="text-xs font-medium">
              End time (HH:MM)
            </label>
            <Input
              id="activity-end"
              placeholder="10:30"
              value={endTime}
              onChange={(e) => setEndTime(e.target.value)}
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="flex flex-col gap-1 sm:col-span-2">
            <label htmlFor="activity-location" className="text-xs font-medium">
              Neighborhood / location
            </label>
            <Input
              id="activity-location"
              placeholder="e.g. Chuo Ward"
              value={locationName}
              onChange={(e) => setLocationName(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="activity-cost" className="text-xs font-medium">
              Cost ({currency})
            </label>
            <Input
              id="activity-cost"
              type="number"
              min="0"
              step="0.01"
              placeholder="0"
              value={costAmount}
              onChange={(e) => setCostAmount(e.target.value)}
            />
          </div>
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="activity-address" className="text-xs font-medium">
            Address (optional)
          </label>
          <Input
            id="activity-address"
            placeholder="Street address or landmark location"
            value={locationAddress}
            onChange={(e) => setLocationAddress(e.target.value)}
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="activity-lat" className="text-xs font-medium">
              Latitude (optional)
            </label>
            <Input
              id="activity-lat"
              type="number"
              step="any"
              placeholder="e.g. 35.6762"
              value={latitudeText}
              onChange={(e) => {
                setLatitudeText(e.target.value);
                if (coordError) setCoordError(null);
              }}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="activity-lon" className="text-xs font-medium">
              Longitude (optional)
            </label>
            <Input
              id="activity-lon"
              type="number"
              step="any"
              placeholder="e.g. 139.6503"
              value={longitudeText}
              onChange={(e) => {
                setLongitudeText(e.target.value);
                if (coordError) setCoordError(null);
              }}
            />
          </div>
        </div>
        {coordError && (
          <p className="text-destructive text-xs">{coordError}</p>
        )}

        <div className="flex flex-col gap-1">
          <label htmlFor="activity-desc" className="text-xs font-medium">
            Notes / description
          </label>
          <Textarea
            id="activity-desc"
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>

        <label className="flex items-center gap-2 text-xs">
          <Checkbox
            checked={isMustVisit}
            onCheckedChange={(checked) => setIsMustVisit(checked === true)}
          />
          <span>Pin as must-visit (preserve across AI edits)</span>
        </label>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="button"
          disabled={isSaving || !title.trim()}
          onClick={() => void handleSubmit()}
        >
          {isSaving
            ? 'Saving...'
            : mode === 'create'
              ? 'Add activity'
              : 'Save changes'}
        </Button>
      </DialogFooter>
    </>
  );
}

export function ActivityEditorDialog(props: ActivityEditorDialogProps) {
  const { open, onOpenChange, mode, activity, currentDayNumber } = props;
  const formKey = `${mode}-${activity?.id ?? 'new'}-${currentDayNumber}`;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {open && (
          <ActivityEditorForm
            key={formKey}
            mode={mode}
            activity={activity}
            currentDayNumber={currentDayNumber}
            days={props.days}
            defaultCurrency={props.defaultCurrency}
            isSaving={props.isSaving}
            onCancel={() => onOpenChange(false)}
            onSave={props.onSave}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

interface DayEditorDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  day: ItineraryDay | null;
  isSaving: boolean;
  onSave: (payload: {
    title: string;
    date: string | null;
    description: string | null;
    notes: string | null;
  }) => Promise<void>;
}

function DayEditorForm({
  day,
  isSaving,
  onCancel,
  onSave,
}: {
  day: ItineraryDay;
  isSaving: boolean;
  onCancel: () => void;
  onSave: DayEditorDialogProps['onSave'];
}) {
  const [title, setTitle] = useState(day.title);
  const [date, setDate] = useState(day.date ?? '');
  const [description, setDescription] = useState(day.description ?? '');
  const [notes, setNotes] = useState(day.notes ?? '');

  return (
    <>
      <DialogHeader>
        <DialogTitle>Edit Day {day.dayNumber}</DialogTitle>
      </DialogHeader>
      <div className="flex flex-col gap-3 py-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="day-title" className="text-xs font-medium">
            Day title
          </label>
          <Input
            id="day-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="day-date" className="text-xs font-medium">
            Date (YYYY-MM-DD)
          </label>
          <Input
            id="day-date"
            placeholder="2026-05-01"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="day-desc" className="text-xs font-medium">
            Overview
          </label>
          <Textarea
            id="day-desc"
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="day-notes" className="text-xs font-medium">
            Personal notes
          </label>
          <Textarea
            id="day-notes"
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="button"
          disabled={isSaving || !title.trim()}
          onClick={() =>
            void onSave({
              title: title.trim(),
              date: date.trim() || null,
              description: description.trim() || null,
              notes: notes.trim() || null,
            })
          }
        >
          {isSaving ? 'Saving...' : 'Save day'}
        </Button>
      </DialogFooter>
    </>
  );
}

export function DayEditorDialog({
  open,
  onOpenChange,
  day,
  isSaving,
  onSave,
}: DayEditorDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {open && day && (
          <DayEditorForm
            key={day.id}
            day={day}
            isSaving={isSaving}
            onCancel={() => onOpenChange(false)}
            onSave={onSave}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
