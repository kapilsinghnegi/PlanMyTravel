'use client';

import Image from 'next/image';
import { ArrowUpRight } from 'lucide-react';
import { useRouter } from 'next/navigation';

const destinations = [
  {
    name: 'Bali',
    country: 'Indonesia',
    description: 'Ubud rice terraces, coastal temples, and unhurried coastal pace.',
    image:
      'https://images.unsplash.com/photo-1577717903315-1691ae25ab3f?q=80&w=1200',
    tag: 'Beaches & culture',
    starterPrompt:
      '6 days in Bali for 2 people focused on Ubud culture, beaches, local food, and balanced daily pacing.',
  },
  {
    name: 'Swiss Alps',
    country: 'Switzerland',
    description: 'Scenic rail passes, alpine trails, and lakeside towns.',
    image:
      'https://images.unsplash.com/photo-1527668752968-14dc70a27c95?q=80&w=1170',
    tag: 'Rail & mountains',
    starterPrompt:
      '4 days in the Swiss Alps from Zurich for 2 people with scenic trains, moderate hikes, and midrange stays.',
  },
  {
    name: 'Kyoto',
    country: 'Japan',
    description: 'Historic shrines, neighborhood markets, and seasonal dining.',
    image:
      'https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e?q=80&w=1200',
    tag: 'Culture & food',
    starterPrompt:
      '5 days in Kyoto for 2 people with temples, Nishiki food stops, and a $2,400 budget.',
  },
];

export function DestinationShowcase() {
  const router = useRouter();

  function handleSelectDestination(starterPrompt: string) {
    sessionStorage.setItem('planmytravel:initial-prompt', starterPrompt);
    router.push('/trips/new');
  }

  return (
    <section id="destinations" className="section-spacing">
      <div className="container-shell">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <p className="eyebrow">A LITTLE INSPIRATION</p>
            <h2 className="section-title mt-3">
              Somewhere worth dreaming about.
            </h2>
            <p className="section-description">
              Pick a sample destination to prefill a trip brief, or start fresh
              with any city, region, or country.
            </p>
          </div>

          <a href="#start-planning" className="text-link">
            Write your own brief <ArrowUpRight size={16} />
          </a>
        </div>

        <div className="mt-10 grid gap-6 md:grid-cols-3">
          {destinations.map((destination) => (
            <article key={destination.name} className="destination-card group">
              <div className="destination-image bg-muted">
                <Image
                  src={destination.image}
                  alt={`${destination.name}, ${destination.country}`}
                  fill
                  loading="lazy"
                  sizes="(max-width: 768px) 100vw, 33vw"
                  className="object-cover"
                />
                <span className="destination-tag">{destination.tag}</span>
              </div>

              <div className="flex items-start justify-between gap-3 pt-4">
                <div className="min-w-0">
                  <h3 className="text-lg font-semibold">{destination.name}</h3>
                  <p className="text-muted-foreground text-sm">
                    {destination.country}
                  </p>
                  <p className="text-muted-foreground mt-2 text-sm leading-6">
                    {destination.description}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => handleSelectDestination(destination.starterPrompt)}
                  aria-label={`Start planning a trip to ${destination.name}`}
                  className="icon-button shrink-0"
                >
                  <ArrowUpRight size={18} />
                </button>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
