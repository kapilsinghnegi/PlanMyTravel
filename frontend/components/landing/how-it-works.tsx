import { Compass, Map, Sparkles } from 'lucide-react';

const steps = [
  {
    number: '01',
    title: 'Tell us what you have in mind',
    description:
      "Share your destination, budget, travel dates, interests, or simply describe the kind of experience you're looking for.",
    icon: Compass,
  },
  {
    number: '02',
    title: 'Research and personalize',
    description:
      'Explore destination insights, attractions, travel options, and estimated costs. Choose what matters most to you.',
    icon: Sparkles,
  },
  {
    number: '03',
    title: 'Make the journey yours',
    description:
      'Get a day-wise itinerary, useful travel links, and a budget breakdown you can save and take with you.',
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
            From first thought to final plan.
          </h2>
          <p className="section-description">
            A better way to plan a journey, with useful research and your
            preferences at the center.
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
