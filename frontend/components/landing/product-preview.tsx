'use client';

import { useState } from 'react';
import {
  BedDouble,
  CalendarDays,
  CheckCircle2,
  ExternalLink,
  MapPin,
  TicketCheck,
  Wallet,
} from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { InlineCitation } from '@/features/trip-creation/components/inline-citation';
import type { ResearchSource } from '@/features/trip-creation/types';

type PreviewTab = 'research' | 'itinerary' | 'budget';

const SAMPLE_SOURCES: Record<'jnto' | 'booking' | 'jr', ResearchSource> = {
  jnto: {
    id: 's_demo_jnto',
    title: 'Japan National Tourism Organization — Kyoto Guide',
    url: 'https://www.japan.travel/en/destinations/kansai/kyoto/',
    publisher: 'JNTO',
    domain: 'japan.travel',
    sourceType: 'official_tourism',
    category: 'tourism',
    trustLevel: 'high',
    confidence: 0.96,
    verification: 'verified',
    retrievedAt: '2026-12-08T09:00:00Z',
    publishedAt: null,
    section: 'attractions',
    citationNumber: 1,
  },
  booking: {
    id: 's_demo_booking',
    title: 'Gion Boutique Inn — Stay Overview',
    url: 'https://www.booking.com/city/jp/kyoto.html',
    publisher: 'Booking.com',
    domain: 'booking.com',
    sourceType: 'booking_platform',
    category: 'accommodation',
    trustLevel: 'medium',
    confidence: 0.88,
    verification: 'verified',
    retrievedAt: '2026-12-08T09:05:00Z',
    publishedAt: null,
    section: 'accommodation',
    citationNumber: 2,
  },
  jr: {
    id: 's_demo_jr',
    title: 'JR West — Haruka Airport Express & Kansai Passes',
    url: 'https://www.westjr.co.jp/global/en/',
    publisher: 'JR West',
    domain: 'westjr.co.jp',
    sourceType: 'official_provider',
    category: 'transport',
    trustLevel: 'high',
    confidence: 0.94,
    verification: 'verified',
    retrievedAt: '2026-12-08T09:06:00Z',
    publishedAt: null,
    section: 'transportation',
    citationNumber: 3,
  },
};

export function ProductPreview() {
  const [activeTab, setActiveTab] = useState<PreviewTab>('research');

  return (
    <section id="product-preview" className="section-spacing section-muted">
      <div className="container-shell">
        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
          <div className="max-w-2xl">
            <p className="eyebrow">INSIDE THE WORKSPACE</p>
            <h2 className="section-title mt-3">
              Structured travel plans with clickable sources.
            </h2>
            <p className="section-description">
              Explore a sample Kyoto workspace preview below. Click any{' '}
              <span className="font-mono text-xs font-semibold">[n]</span>{' '}
              citation badge to inspect how PlanMyTravel attaches evidence to
              attractions, budgets, itineraries, and external booking links.
            </p>
          </div>

          <div
            role="tablist"
            aria-label="Workspace preview tabs"
            className="border-border bg-background inline-flex flex-wrap gap-1 rounded-xl border p-1"
          >
            <Button
              type="button"
              role="tab"
              id="preview-tab-research"
              aria-controls="preview-tabpanel"
              aria-selected={activeTab === 'research'}
              size="sm"
              variant={activeTab === 'research' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('research')}
            >
              Research &amp; Citations
            </Button>
            <Button
              type="button"
              role="tab"
              id="preview-tab-itinerary"
              aria-controls="preview-tabpanel"
              aria-selected={activeTab === 'itinerary'}
              size="sm"
              variant={activeTab === 'itinerary' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('itinerary')}
            >
              Day Itinerary
            </Button>
            <Button
              type="button"
              role="tab"
              id="preview-tab-budget"
              aria-controls="preview-tabpanel"
              aria-selected={activeTab === 'budget'}
              size="sm"
              variant={activeTab === 'budget' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('budget')}
            >
              FX Budget &amp; Bookings
            </Button>
          </div>
        </div>

        <Card className="mt-8 overflow-hidden shadow-sm">
          <CardHeader className="border-border bg-muted/30 border-b pb-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <CardTitle className="flex flex-wrap items-center gap-2 text-base">
                  <span>Kyoto Autumn Culture &amp; Food</span>
                  <Badge variant="outline">City scope</Badge>
                  <Badge variant="secondary">5 days · 2 travellers</Badge>
                </CardTitle>
                <CardDescription className="mt-1 text-xs">
                  Interactive sample workspace — live trips fetch fresh web
                  evidence and FX rates for your own brief.
                </CardDescription>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Badge variant="outline">Target: USD 2,400</Badge>
                <Badge variant="secondary">Estimated within budget</Badge>
              </div>
            </div>
          </CardHeader>

          <CardContent
            id="preview-tabpanel"
            role="tabpanel"
            aria-labelledby={`preview-tab-${activeTab}`}
            className="pt-6"
          >
            {activeTab === 'research' && (
              <div className="grid gap-4 md:grid-cols-2">
                <div className="border-border bg-background rounded-xl border p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <MapPin className="text-accent size-4" />
                      <h3 className="text-sm font-semibold">
                        Fushimi Inari Taisha
                      </h3>
                      <Badge variant="secondary" className="text-[10px]">
                        Must visit
                      </Badge>
                      <InlineCitation
                        sources={[SAMPLE_SOURCES.jnto]}
                        evidenceRefs={[
                          {
                            claimType: 'opening_hours',
                            claimKey: 'fushimi_hours',
                            sourceId: SAMPLE_SOURCES.jnto.id,
                            excerpt:
                              'Open 24 hours; early morning avoids main tour groups.',
                            status: 'verified',
                            trustLevel: 'high',
                            citationNumber: 1,
                          },
                        ]}
                      />
                    </div>
                    <Badge variant="outline" className="text-[10px]">
                      Verified
                    </Badge>
                  </div>
                  <p className="text-muted-foreground mt-2 text-xs leading-5">
                    Mountain shrine trails lined with vermilion torii gates.
                    Hours verified 24/7; allow 2–2.5 hours before 8:30 AM.
                  </p>
                </div>

                <div className="border-border bg-background rounded-xl border p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <BedDouble className="text-accent size-4" />
                      <h3 className="text-sm font-semibold">
                        Gion Boutique Machiya
                      </h3>
                      <Badge variant="default" className="text-[10px]">
                        Selected stay
                      </Badge>
                      <InlineCitation
                        sources={[SAMPLE_SOURCES.booking]}
                        evidenceRefs={[
                          {
                            claimType: 'price',
                            claimKey: 'stay_nightly',
                            sourceId: SAMPLE_SOURCES.booking.id,
                            excerpt:
                              'Midrange guesthouse rates typically range around USD 175–210 per room/night.',
                            status: 'estimated',
                            trustLevel: 'medium',
                            citationNumber: 2,
                          },
                        ]}
                      />
                    </div>
                    <Badge variant="outline" className="text-[10px]">
                      Midrange tier
                    </Badge>
                  </div>
                  <p className="text-muted-foreground mt-2 text-xs leading-5">
                    Est. $185/room/night ($740 / 4 nights). Anchors Day 1–4
                    evening routes and local dining scores.
                  </p>
                </div>
              </div>
            )}

            {activeTab === 'itinerary' && (
              <div className="space-y-3">
                <div className="border-border bg-background rounded-xl border p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <CalendarDays className="text-accent size-4" />
                      <h3 className="text-sm font-semibold">
                        Day 1: Southern Shrines &amp; Higashiyama
                      </h3>
                    </div>
                    <Badge variant="outline" className="text-[10px]">
                      Anchored to Gion Stay
                    </Badge>
                  </div>
                  <div className="mt-3 space-y-2.5">
                    <div className="border-border/80 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-[11px] font-medium">
                          08:00–10:30
                        </span>
                        <span className="font-medium">Fushimi Inari Taisha</span>
                        <InlineCitation sources={[SAMPLE_SOURCES.jnto]} />
                      </div>
                      <span className="text-muted-foreground">
                        Attraction · Free entry
                      </span>
                    </div>
                    <div className="border-border/80 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-[11px] font-medium">
                          18:30–20:00
                        </span>
                        <span className="font-medium">
                          Favorite Ramen Spot (Custom stop)
                        </span>
                        <Badge variant="outline" className="text-[10px]">
                          User-added
                        </Badge>
                      </div>
                      <span className="text-muted-foreground">
                        Unverified custom note
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'budget' && (
              <div className="grid gap-4 md:grid-cols-2">
                <div className="border-border bg-background rounded-xl border p-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Wallet className="text-accent size-4" />
                      <h3 className="text-sm font-semibold">
                        FX-Converted Breakdown (USD)
                      </h3>
                    </div>
                    <Badge variant="secondary" className="text-[10px]">
                      Frankfurter FX
                    </Badge>
                  </div>
                  <div className="mt-3 space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1">
                        Accommodation (4 nights, 1 room)
                        <InlineCitation sources={[SAMPLE_SOURCES.booking]} />
                      </span>
                      <span className="font-medium">$740</span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1">
                        Airport &amp; Rail (Orig: JPY 18,400)
                        <InlineCitation sources={[SAMPLE_SOURCES.jr]} />
                      </span>
                      <span className="font-medium">~$123</span>
                    </div>
                  </div>
                </div>

                <div className="border-border bg-background rounded-xl border p-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <TicketCheck className="text-accent size-4" />
                      <h3 className="text-sm font-semibold">
                        Booking Readiness Checklist
                      </h3>
                    </div>
                    <Badge variant="outline" className="text-[10px]">
                      External providers only
                    </Badge>
                  </div>
                  <div className="mt-3 space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5">
                        <CheckCircle2 className="text-accent size-3.5" />
                        Accommodation · Pending user booking
                      </span>
                      <span className="text-accent inline-flex items-center gap-1 font-medium">
                        Provider link <ExternalLink className="size-3" />
                      </span>
                    </div>
                    <p className="text-muted-foreground text-[11px] leading-4">
                      Informational travel articles are separated from
                      actionable booking links so you always know what can be
                      reserved externally.
                    </p>
                  </div>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
