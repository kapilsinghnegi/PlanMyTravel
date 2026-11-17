import { Wallet, MapPin, CalendarDays, SlidersHorizontal } from 'lucide-react';

const features = [
  {
    icon: MapPin,
    title: 'Discover places that fit you',
    description:
      'Explore destinations and attractions based on your interests, travel style, and budget.',
  },
  {
    icon: CalendarDays,
    title: 'Build a thoughtful itinerary',
    description:
      'Organize experiences into practical day-wise plans, with time to explore.',
  },
  {
    icon: Wallet,
    title: 'Understand your travel budget',
    description:
      'See estimated expenses by category and understand where your money may go.',
  },
  {
    icon: SlidersHorizontal,
    title: 'Stay in control',
    description:
      "Choose must-visit places, exclude what doesn't interest you, and refine plans through conversation.",
  },
];

export function FeatureSection() {
  return (
    <section id="features" className="section-spacing">
      <div className="container-shell">
        <div className="max-w-2xl">
          <p className="eyebrow">MADE FOR YOUR KIND OF TRAVEL</p>
          <h2 className="section-title mt-3">
            Thoughtful planning. Without the overwhelm.
          </h2>
          <p className="section-description">
            Everything you need to shape a better trip, brought together in one
            planning experience.
          </p>
        </div>

        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {features.map((feature) => {
            const Icon = feature.icon;

            return (
              <article key={feature.title} className="feature-card">
                <span className="bg-accent-soft text-accent flex size-11 items-center justify-center rounded-xl">
                  <Icon size={21} />
                </span>

                <h3 className="mt-5 font-semibold">{feature.title}</h3>

                <p className="text-muted-foreground mt-2 text-sm leading-6">
                  {feature.description}
                </p>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
