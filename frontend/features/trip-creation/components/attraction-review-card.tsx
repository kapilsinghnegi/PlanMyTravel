'use client';

import React, { useState } from 'react';
import {
  Check,
  Clock,
  Coins,
  Compass,
  MapPin,
  Sparkles,
  Star,
  X,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import type {
  AttractionCandidate,
  AttractionSelectionState,
} from '@/features/trip-creation/types/itinerary';
import { googleImagesSearchUrl } from '@/features/trip-creation/services/research-mapping';
import { ConfidenceBadge, EntityImage, ExternalLinksBar } from './entity-image';
import { cn } from '@/lib/utils';

interface AttractionReviewCardProps {
  shortlist: AttractionCandidate[];
  destination?: string;
  isSubmitting?: boolean;
  onSubmit: (selections: Record<string, string>) => Promise<void>;
}

export function AttractionReviewCard({
  shortlist,
  destination = 'your destination',
  isSubmitting = false,
  onSubmit,
}: AttractionReviewCardProps) {
  const [selections, setSelections] = useState<Record<string, AttractionSelectionState>>(
    () => {
      const initial: Record<string, AttractionSelectionState> = {};
      for (const item of shortlist) {
        initial[item.id] = item.selectionState || 'recommended';
      }
      return initial;
    }
  );

  const setItemState = (id: string, state: AttractionSelectionState) => {
    setSelections((prev) => ({
      ...prev,
      [id]: state,
    }));
  };

  const handleAcceptAll = async () => {
    const allAccepted: Record<string, string> = {};
    for (const item of shortlist) {
      allAccepted[item.id] = 'recommended';
    }
    setSelections(allAccepted as Record<string, AttractionSelectionState>);
    await onSubmit(allAccepted);
  };

  const handleSubmit = async () => {
    await onSubmit(selections);
  };

  const mustVisitCount = Object.values(selections).filter((s) => s === 'must_visit').length;
  const excludedCount = Object.values(selections).filter((s) => s === 'excluded').length;
  const includedCount = shortlist.length - excludedCount;

  return (
    <div className="flex flex-col gap-6">
      <Card className="border-primary/20 bg-card/60 backdrop-blur">
        <CardHeader>
          <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
            <div>
              <div className="flex items-center gap-2">
                <Compass className="text-primary size-5" />
                <CardTitle className="text-xl">
                  Curated Highlights for {destination}
                </CardTitle>
              </div>
              <CardDescription className="mt-1">
                Review shortlisted attractions and excursions. Mark must-visits to guarantee them in your schedule, or skip any spots you prefer not to visit.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant="outline" className="gap-1">
                <Sparkles className="text-primary size-3" />
                {shortlist.length} Shortlisted
              </Badge>
              <Badge variant="secondary" className="gap-1">
                <Star className="size-3" />
                {mustVisitCount} Must Visit
              </Badge>
              {excludedCount > 0 && (
                <Badge variant="outline" className="gap-1">
                  <X className="size-3" />
                  {excludedCount} Excluded
                </Badge>
              )}
            </div>
          </div>
        </CardHeader>

        <CardContent>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {shortlist.map((candidate) => {
              const state = selections[candidate.id] || 'recommended';
              const isExcluded = state === 'excluded';
              const isMustVisit = state === 'must_visit';
              const searchUrl =
                candidate.imageSearchUrl ||
                googleImagesSearchUrl(candidate.name, destination, candidate.category);

              return (
                <div
                  key={candidate.id}
                  className={cn(
                    'flex flex-col justify-between rounded-lg border transition-all',
                    isExcluded
                      ? 'border-dashed bg-muted/30 opacity-60'
                      : isMustVisit
                        ? 'border-primary/50 bg-primary/5 shadow-sm'
                        : 'border-border bg-card/40'
                  )}
                >
                  <div>
                    <EntityImage
                      imageUrl={candidate.imageUrl}
                      sourceName={candidate.imageSourceName}
                      attribution={candidate.imageAttribution}
                      alt={candidate.name}
                      className="aspect-video w-full rounded-b-none"
                    />

                    <div className="flex flex-col gap-2 p-3.5">
                      <div className="flex items-start justify-between gap-1.5">
                        <div className="min-w-0">
                          <h4
                            className={cn(
                              'text-sm font-medium leading-tight',
                              isExcluded ? 'text-muted-foreground line-through' : 'text-foreground'
                            )}
                          >
                            {candidate.name}
                          </h4>
                          {(candidate.geographicZone || candidate.locationName) && (
                            <p className="text-muted-foreground mt-0.5 flex items-center gap-1 text-[11px]">
                              <MapPin className="size-3 shrink-0" />
                              <span className="truncate">
                                {candidate.geographicZone ?? candidate.locationName}
                              </span>
                            </p>
                          )}
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                          <Badge variant="outline" className="text-[10px] font-normal">
                            {candidate.category}
                          </Badge>
                          {candidate.isDayTrip && (
                            <Badge variant="secondary" className="text-[10px]">
                              Day trip
                            </Badge>
                          )}
                        </div>
                      </div>

                      <p className="text-muted-foreground line-clamp-2 text-xs">
                        {candidate.description}
                      </p>

                      <div className="text-muted-foreground flex flex-wrap items-center gap-2 pt-1 text-[11px]">
                        {candidate.estimatedDurationMinutes && (
                          <span className="inline-flex items-center gap-1">
                            <Clock className="size-3" />
                            {candidate.estimatedDurationMinutes} mins
                          </span>
                        )}
                        {candidate.costEstimate !== null &&
                          candidate.costEstimate !== undefined && (
                            <span className="inline-flex items-center gap-0.5">
                              <Coins className="size-3" />
                              {candidate.costEstimate === 0
                                ? 'Free'
                                : `~${candidate.costEstimate} ${candidate.currency || 'USD'}`}
                            </span>
                          )}
                        <ConfidenceBadge confidence={candidate.confidenceStatus} />
                      </div>

                      {candidate.openingHours && (
                        <p className="text-muted-foreground text-[11px]">
                          Hours: {candidate.openingHours}
                        </p>
                      )}

                      <ExternalLinksBar
                        links={candidate.bookingLinks}
                        imageSearchUrl={searchUrl}
                      />

                      {candidate.matchReasons && candidate.matchReasons.length > 0 && (
                        <div className="pt-0.5">
                          <Badge variant="secondary" className="text-[10px] font-normal">
                            {candidate.matchReasons[0]}
                          </Badge>
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="border-border/50 bg-muted/10 flex items-center justify-between gap-1 rounded-b-lg border-t p-2 text-xs">
                    <Button
                      type="button"
                      variant={isMustVisit ? 'default' : 'ghost'}
                      size="sm"
                      className="h-7 gap-1 px-2 text-[11px]"
                      onClick={() =>
                        setItemState(
                          candidate.id,
                          isMustVisit ? 'recommended' : 'must_visit'
                        )
                      }
                    >
                      <Star className="size-3" />
                      Must Visit
                    </Button>

                    <Button
                      type="button"
                      variant={!isMustVisit && !isExcluded ? 'secondary' : 'ghost'}
                      size="sm"
                      className="h-7 gap-1 px-2 text-[11px]"
                      onClick={() => setItemState(candidate.id, 'recommended')}
                    >
                      <Check className="size-3" />
                      Include
                    </Button>

                    <Button
                      type="button"
                      variant={isExcluded ? 'destructive' : 'ghost'}
                      size="sm"
                      className="h-7 gap-1 px-2 text-[11px]"
                      onClick={() =>
                        setItemState(
                          candidate.id,
                          isExcluded ? 'recommended' : 'excluded'
                        )
                      }
                    >
                      <X className="size-3" />
                      Skip
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        </CardContent>

        <CardFooter className="bg-muted/20 flex flex-col-reverse gap-3 border-t px-6 py-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-muted-foreground text-xs">
            {includedCount} attractions selected ({mustVisitCount} marked must-visit)
          </p>
          <div className="flex w-full items-center gap-2 sm:w-auto">
            <Button
              type="button"
              variant="outline"
              disabled={isSubmitting}
              onClick={handleAcceptAll}
              className="flex-1 text-xs sm:flex-initial"
            >
              Accept All &amp; Build
            </Button>
            <Button
              type="button"
              disabled={isSubmitting || includedCount === 0}
              onClick={handleSubmit}
              className="flex-1 gap-1.5 text-xs sm:flex-initial"
            >
              <Sparkles className="size-3.5" />
              {isSubmitting ? 'Building Schedule...' : 'Build My Plan'}
            </Button>
          </div>
        </CardFooter>
      </Card>
    </div>
  );
}
