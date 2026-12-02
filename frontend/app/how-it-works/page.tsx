import type { Metadata } from 'next';
import Link from 'next/link';
import {
  ArrowRight,
  BookOpenCheck,
  CalendarDays,
  Compass,
  FileDown,
  MessageSquare,
  TicketCheck,
  Wallet,
} from 'lucide-react';

import { FinalCtaSection } from '@/components/landing/final-cta';
import { Footer } from '@/components/layout/footer';
import { Navbar } from '@/components/layout/navbar';
import { Badge } from '@/components/ui/badge';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';

export const metadata: Metadata = {
  title: 'How It Works — PlanMyTravel',
  description:
    'See how PlanMyTravel guides you from an initial travel idea to source-backed destination research, personalized day-wise itineraries, budget clarity, booking readiness, and shareable PDF briefs.',
};

const JOURNEY_STEPS = [
  {
    number: '01',
    icon: MessageSquare,
    badge: 'No sign-up required to start',
    title: 'Start with Your Travel Idea',
    summary:
      'Share where you want to go, your travel dates (exact, monthly, or flexible), number of travelers, budget, interests, and pace in natural conversation.',
    highlights: [
      'Begin immediately as a guest—no long intake forms required.',
      'Edit any field directly in the Trip Details panel whenever plans change.',
      'Sign in anytime to save trips permanently across devices or claim guest trips.',
    ],
  },
  {
    number: '02',
    icon: Compass,
    badge: 'Source-backed [n] citations',
    title: 'Research Your Destination',
    summary:
      'Explore destination insights, curated attractions, local restaurants, accommodation tiers, and transport routes grounded in real retrieved web sources.',
    highlights: [
      'Click any [n] citation badge to inspect the publisher, trust level, and source URL.',
      'Compare Budget, Midrange, and Premium accommodation tiers before picking a stay.',
      'Retry individual research categories anytime without losing completed sections.',
    ],
  },
  {
    number: '03',
    icon: CalendarDays,
    badge: 'Balanced daily pacing',
    title: 'Build Your Itinerary',
    summary:
      'Generate a personalized day-by-day travel plan tailored to your destination scope, must-visit picks, and selected accommodation.',
    highlights: [
      'Mark favorite attractions as Must visit or exclude stops you want to skip.',
      'Reorder or edit activities directly, save named checkpoints, and finalize versions.',
      'Ask AI for itinerary adjustments and review diffed proposals before approving.',
    ],
  },
  {
    number: '04',
    icon: Wallet,
    badge: 'Multi-currency clarity',
    title: 'Understand Your Budget',
    summary:
      'Review estimated expenses by category—accommodation, transport, food, and activities—converted into your chosen currency with clear source context.',
    highlights: [
      'Distinguishes verified quotes from indicative research estimates.',
      'Shows original local currencies alongside converted amounts and exchange-rate dates.',
      'Highlights unpriced or unconverted categories instead of guessing missing totals.',
    ],
  },
  {
    number: '05',
    icon: TicketCheck,
    badge: 'External providers only',
    title: 'Review Booking Options',
    summary:
      'Organize what needs to be reserved—stays, flights, rail journeys, airport transfers, and attraction tickets—with actionable external provider links.',
    highlights: [
      'Keeps informational travel articles separate from actual booking links.',
      'Track each item as Pending, Booked, Skipped, or Not required as you prepare.',
      'Actual reservations, live pricing, availability, and payments happen on external provider websites.',
    ],
  },
  {
    number: '06',
    icon: FileDown,
    badge: 'Read-only links & PDFs',
    title: 'Save, Share & Export',
    summary:
      'Keep all your trips organized in My Trips, share read-only itineraries with companions, or download a formatted PDF travel brief for offline access.',
    highlights: [
      'Signed-in users can create revocable read-only share links with optional expiry.',
      'Shared snapshots automatically hide private booking references and personal notes.',
      'Export a printable 7-section PDF complete with inline [n] citations and source links.',
    ],
  },
];

export default function HowItWorksPage() {
  return (
    <>
      <Navbar />
      <main>
        <section className="hero-section border-border border-b">
          <div className="container-shell py-14 md:py-20">
            <div className="max-w-3xl">
              <p className="eyebrow">
                <BookOpenCheck size={15} />
                HOW PLANMYTRAVEL WORKS
              </p>
              <h1 className="mt-4 text-4xl leading-[1.1] font-semibold tracking-tighter sm:text-5xl">
                From an open travel idea to a plan you can trust.
              </h1>
              <p className="text-muted-foreground mt-5 max-w-2xl text-base leading-7 sm:text-lg">
                PlanMyTravel walks you through six calm, structured stages—combining
                conversational planning, source-backed destination research,
                multi-currency budgeting, and external booking readiness without
                marketplace clutter.
              </p>

              <div className="mt-8 flex flex-wrap items-center gap-3">
                <Link href="/trips/new" className="button-primary">
                  Start planning
                  <ArrowRight size={16} />
                </Link>
                <Link href="/my-trips" className="button-secondary">
                  View My Trips
                </Link>
              </div>
            </div>
          </div>
        </section>

        <section
          aria-label="Six stages of planning with PlanMyTravel"
          className="section-spacing section-muted"
        >
          <div className="container-shell">
            <div className="max-w-2xl">
              <p className="eyebrow">THE 6-STEP JOURNEY</p>
              <h2 className="section-title mt-3">
                Every stage stays in your control.
              </h2>
              <p className="section-description">
                Move at your own pace—refine details anytime, inspect every
                source behind a recommendation, and export or share when ready.
              </p>
            </div>

            <div className="mt-10 grid gap-6 md:grid-cols-2">
              {JOURNEY_STEPS.map((step) => {
                const Icon = step.icon;

                return (
                  <Card key={step.number} className="shadow-none">
                    <CardHeader className="gap-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-3">
                          <span className="bg-accent-soft text-accent flex size-10 shrink-0 items-center justify-center rounded-xl">
                            <Icon className="size-5" />
                          </span>
                          <span className="text-accent font-mono text-xs font-semibold tracking-wider">
                            STEP {step.number}
                          </span>
                        </div>
                        <Badge variant="outline" className="text-[11px]">
                          {step.badge}
                        </Badge>
                      </div>
                      <CardTitle className="text-lg">{step.title}</CardTitle>
                      <CardDescription className="text-sm leading-6">
                        {step.summary}
                      </CardDescription>
                    </CardHeader>
                    <CardContent>
                      <ul className="text-muted-foreground space-y-2 text-sm leading-6">
                        {step.highlights.map((item) => (
                          <li key={item} className="flex items-start gap-2.5">
                            <span
                              aria-hidden="true"
                              className="bg-accent mt-2 size-1.5 shrink-0 rounded-full"
                            />
                            <span>{item}</span>
                          </li>
                        ))}
                      </ul>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          </div>
        </section>

        <FinalCtaSection />
      </main>
      <Footer />
    </>
  );
}
