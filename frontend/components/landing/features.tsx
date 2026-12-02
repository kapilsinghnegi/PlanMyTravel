import {
  CalendarDays,
  KeyRound,
  MapPin,
  Share2,
  TicketCheck,
  Wallet,
} from 'lucide-react';

const features = [
  {
    icon: MapPin,
    title: 'Curated places & dining',
    description:
      'Mark must-visit attractions, skip what does not fit, and browse restaurants tagged by meal suitability, area, and budget tier.',
  },
  {
    icon: CalendarDays,
    title: 'Geography-aware itineraries',
    description:
      'Distinguishes country vs. city scope, anchors daily routes to your selected hotel, and supports checkpoints and diffed AI edit proposals.',
  },
  {
    icon: Wallet,
    title: 'Multi-currency FX budgets',
    description:
      'Converts local prices into your target currency with cached Frankfurter rates while separating verified quotes from indicative estimates.',
  },
  {
    icon: TicketCheck,
    title: 'Booking readiness hygiene',
    description:
      'Tracks stays, flights, rail, airport transfers, and tickets cleanly while keeping informational articles out of booking buttons.',
  },
  {
    icon: Share2,
    title: 'Read-only shares & PDF briefs',
    description:
      'Create revocable public share links and export 7-section printable PDFs carrying inline [n] citations without private booking notes.',
  },
  {
    icon: KeyRound,
    title: 'Guest access & BYOK keys',
    description:
      'Start planning as a guest, create an account to manage your trips, and optionally connect your own AI provider keys for greater control.',
  },
];

export function FeatureSection() {
  return (
    <section id="features" className="section-spacing">
      <div className="container-shell">
        <div className="max-w-2xl">
          <p className="eyebrow">BUILT FOR REAL PLANNING</p>
          <h2 className="section-title mt-3">
            Thoughtful planning. Without the chaos.
          </h2>
          <p className="section-description">
            Everything you need to research destinations, weigh trade-offs, and
            prepare bookings—all synchronized in one workspace.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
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
