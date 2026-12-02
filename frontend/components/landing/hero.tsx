'use client';

import Image from 'next/image';
import Link from 'next/link';
import { useState } from 'react';
import { ArrowRight, CheckCircle2, Sparkles } from 'lucide-react';
import { useRouter } from 'next/navigation';

const QUICK_PROMPTS = [
  {
    label: 'Kyoto · 5 days · Food & temples',
    prompt:
      '5 days in Kyoto for 2 people in November with a $2,400 total budget, historic temples, street food, and a calm pace.',
  },
  {
    label: 'Swiss Alps · 4 days · Scenic rail',
    prompt:
      '4 days in the Swiss Alps from Zurich for 2 adults with scenic train routes, alpine hikes, and midrange stays.',
  },
  {
    label: 'Bali · 6 days · Coast & culture',
    prompt:
      '6 days in Bali focused on Ubud culture, beaches, local food, and balanced daily pacing.',
  },
];

const HERO_IMAGE_URL =
  'https://images.unsplash.com/photo-1516483638261-f4dbaf036963?w=1200&q=85';

export function HeroSection() {
  const [prompt, setPrompt] = useState('');
  const [message, setMessage] = useState('');
  const router = useRouter();

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!prompt.trim()) {
      setMessage("Tell us a little about the trip you're imagining.");
      return;
    }

    const trimmedPrompt = prompt.trim();
    sessionStorage.setItem('planmytravel:initial-prompt', trimmedPrompt);
    router.push('/trips/new');
  }

  return (
    <section id="start-planning" className="hero-section">
      <div className="container-shell grid items-center gap-10 py-12 md:py-16 lg:grid-cols-[1.08fr_0.92fr] lg:gap-12">
        <div className="max-w-2xl min-w-0">
          <div className="eyebrow">
            <Sparkles size={15} />
            AI TRAVEL RESEARCH &amp; PLANNING
          </div>

          <h1 className="mt-5 text-4xl leading-[1.1] font-semibold tracking-tighter sm:text-5xl lg:text-6xl">
            Travel more.
            <span className="text-accent block">Plan smarter.</span>
          </h1>
          <p className="text-muted-foreground mt-5 max-w-xl text-base leading-6 sm:text-lg sm:leading-7">
            Research destinations, build personalized day-by-day itineraries,
            understand your travel budget, and organize everything in one
            place—with an AI travel planner that keeps you in control.
          </p>

          <form onSubmit={handleSubmit} className="prompt-card mt-8">
            <label htmlFor="trip-prompt" className="text-base font-semibold">
              Where would you love to go?
            </label>

            <textarea
              id="trip-prompt"
              value={prompt}
              onChange={(event) => {
                setPrompt(event.target.value);
                setMessage('');
              }}
              placeholder="A 5-day trip to Japan for 2 people with cultural landmarks, local food, and a $2,500 budget..."
              rows={3}
              className="placeholder:text-muted-foreground mt-2 w-full resize-none bg-transparent text-sm leading-6 outline-none"
            />

            <div className="mt-3 flex flex-wrap gap-1.5">
              {QUICK_PROMPTS.map((sample) => (
                <button
                  key={sample.label}
                  type="button"
                  onClick={() => {
                    setPrompt(sample.prompt);
                    setMessage('');
                  }}
                  className="border-border bg-muted/40 hover:bg-muted text-muted-foreground hover:text-foreground rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors"
                >
                  {sample.label}
                </button>
              ))}
            </div>

            <div className="border-border mt-4 flex flex-col gap-3 border-t pt-4 sm:flex-row sm:items-center sm:justify-between">
              <span className="text-muted-foreground w-75 text-xs">
                Start as a guest or sign in anytime to save and share trips.
              </span>

              <div className="flex items-center justify-evenly gap-2">
                <a href="#product-preview" className="button-secondary py-2.5">
                  See preview
                </a>
                <button type="submit" className="button-primary">
                  Start planning
                  <ArrowRight size={16} />
                </button>
              </div>
            </div>

            {message && (
              <p role="status" className="text-accent mt-3 text-xs font-medium">
                {message}
              </p>
            )}
          </form>

          <div className="text-muted-foreground mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="text-accent size-3.5" />
              Source-backed [n] citations
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="text-accent size-3.5" />
              Editable itineraries &amp; PDF export
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="text-accent size-3.5" />
              No booking lock-in or checkout traps
            </span>
          </div>
        </div>

        <div className="hero-image-wrap min-w-0">
          <div className="border-border bg-muted relative h-full min-h-95 overflow-hidden rounded-[24px] border md:min-h-120">
            <Image
              src={HERO_IMAGE_URL}
              alt="Sunlit coastal cliffs along the Mediterranean Sea"
              fill
              priority
              sizes="(max-width: 1024px) 100vw, 46vw"
              className="object-cover"
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-linear-to-b from-[#0f1f27]/60 via-transparent to-[#0f1f27]/25"
            />

            <div className="absolute top-5 right-5 left-5 flex flex-col px-1 md:top-6 md:left-6">
              <span className="text-sm font-semibold text-white sm:text-base">
                Thoughtful journeys, backed by evidence
              </span>
              <span className="text-xs text-white/85 sm:text-sm">
                Research, itineraries, budgets, and external booking links.
              </span>
            </div>
          </div>

          <div className="floating-card">
            <div className="flex items-center gap-2.5">
              <span className="bg-accent-soft text-accent flex size-9 shrink-0 items-center justify-center rounded-full">
                <Sparkles className="size-4.5" />
              </span>
              <div className="min-w-0">
                <p className="text-sm font-semibold">
                  Planning, not a marketplace
                </p>
                <p className="text-muted-foreground text-xs">
                  Verifiable sources · External bookings
                </p>
              </div>
            </div>
            <p className="text-muted-foreground mt-3 text-xs leading-5">
              Compare hotel tiers, FX-converted costs, and balanced day routes
              before clicking out to official providers.{' '}
              <Link
                href="/trips/new"
                className="text-accent font-medium hover:underline"
              >
                Try a trip →
              </Link>
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
