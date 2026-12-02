import { Compass, Map, Sparkles } from 'lucide-react';

const steps = [
  {
    number: '01',
    title: 'Shape your trip through conversation',
    description:
      'Share destination, duration, exact or flexible dates, departure city, travellers, and budget naturally—then adjust any field directly in Trip Details before confirming.',
    icon: Compass,
  },
  {
    number: '02',
    title: 'Run durable, source-backed research',
    description:
      'Background research gathers live web evidence for attractions, restaurants, hotel tiers, transport routes, and local costs with clickable [n] citations and per-category retries.',
    icon: Sparkles,
  },
  {
    number: '03',
    title: 'Build itineraries, budgets & checklists',
    description:
      'Generate balanced day-wise plans anchored to your selected stay, review FX-aware budget totals, track external bookings, share read-only links, or export a PDF.',
    icon: Map,
  },
];

export function HowItWorks() {
  return (
    <section id="how-it-works" className="section-spacing section-muted">
      <div className="container-shell">
        <div className="mx-auto max-w-2xl text-center">
          <p className="eyebrow justify-center">SIMPLE BY DESIGN</p>
          <h2 className="section-title mt-3">
            From first thought to structured plan.
          </h2>
          <p className="section-description">
            An organized planning flow with real web research, explicit user
            confirmation, and zero booking guesswork.
          </p>
        </div>

        <div className="mt-14 grid gap-10 md:grid-cols-3 md:gap-8">
          {steps.map((step) => {
            const Icon = step.icon;

            return (
              <article key={step.number} className="step-card">
                <div className="flex items-center justify-between">
                  <span className="text-accent text-sm font-semibold">
                    {step.number}
                  </span>
                  <span className="bg-accent-soft text-accent flex size-12 items-center justify-center rounded-2xl">
                    <Icon size={22} />
                  </span>
                </div>

                <h3 className="mt-7 text-xl font-semibold tracking-tight">
                  {step.title}
                </h3>

                <p className="text-muted-foreground mt-3 text-sm leading-7">
                  {step.description}
                </p>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
