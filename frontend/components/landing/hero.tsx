'use client';

import { useState } from 'react';
import { ArrowRight, Sparkles } from 'lucide-react';
import { useRouter } from 'next/navigation';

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
      <div className="container-shell grid items-center gap-12 py-14 lg:grid-cols-[1.05fr_0.95fr]">
        <div className="max-w-2xl">
          <div className="eyebrow">
            <Sparkles size={15} />
            YOUR AI TRAVEL COMPANION
          </div>

          <h1 className="mt-6 text-5xl leading-12 font-semibold tracking-tighter sm:text-6xl sm:leading-16">
            Travel more.
            <span className="text-accent block">Plan smarter.</span>
          </h1>
          <p className="text-muted-foreground mt-6 max-w-xl text-base leading-6 sm:text-lg sm:leading-7">
            From a vague travel idea to a thoughtfully planned journey. Discover
            destinations, explore experiences, and create an itinerary that
            feels like yours.
          </p>

          <form onSubmit={handleSubmit} className="prompt-card mt-9">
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
              placeholder="A 5-day trip to Japan with beautiful scenery, local food, and cultural experiences..."
              rows={3}
              className="placeholder:text-muted-foreground mt-2 w-full resize-none bg-transparent text-sm leading-6 outline-none"
            />

            <div className="border-border mt-4 flex flex-col gap-3 border-t pt-4 sm:flex-row sm:items-center sm:justify-between">
              <span className="text-muted-foreground text-xs">
                Start with an idea. We&apos;ll help with the details.
              </span>

              <button type="submit" className="button-primary">
                Start planning
                <ArrowRight size={16} />
              </button>
            </div>

            {message && (
              <p role="status" className="text-accent mt-3 text-xs">
                {message}
              </p>
            )}
          </form>

          <div className="text-muted-foreground mt-5 flex items-center gap-2 text-xs">
            <span className="bg-accent size-2 rounded-full" />
            No complicated forms. No booking commitment.
          </div>
        </div>

        <div className="hero-image-wrap">
          <div
            className="hero-image"
            role="img"
            aria-label="Scenic coastal destination"
          />

          <div className="floating-card">
            <div className="flex items-center gap-2">
              <span className="bg-accent-soft text-accent flex size-9 items-center justify-center rounded-full">
                <Sparkles className="size-5" />
              </span>
              <div>
                <p className="text-sm font-semibold">Your next adventure</p>
                <p className="text-muted-foreground text-xs">
                  Thoughtfully planned
                </p>
              </div>
            </div>
            <p className="text-muted-foreground mt-3 text-sm leading-5">
              Personalized experiences, practical research, and a budget that
              makes sense.
            </p>
          </div>

          <div className="image-caption">
            <span className="text-sm font-semibold text-white sm:text-base">
              Find your somewhere
            </span>
            <span className="text-xs text-white/75 sm:text-sm">
              The world is waiting.
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}
