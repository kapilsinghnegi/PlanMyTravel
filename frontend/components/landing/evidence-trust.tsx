import { BookOpenCheck, ShieldCheck, Wallet } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';

const pillars = [
  {
    icon: BookOpenCheck,
    badge: 'Claim-level provenance',
    title: 'Inline [n] citations, not unverified prose',
    description:
      'Recommendations, opening hours, transit options, and budget items carry direct references to retrieved sources—with honest Unverified or User-added badges whenever a note comes from you.',
  },
  {
    icon: Wallet,
    badge: 'Conservative math',
    title: 'Honest FX conversion & unpriced alerts',
    description:
      'PlanMyTravel preserves original currencies, flags reference exchange rates older than 5 days, and highlights missing categories instead of pretending incomplete data fits your budget.',
  },
  {
    icon: ShieldCheck,
    badge: 'Your keys, your privacy',
    title: 'External booking transparency & BYOK',
    description:
      'We never process payments or sell inventory. Actionable links go directly to external providers, public share links omit personal notes and booking codes, and BYOK keys are encrypted.',
  },
];

export function EvidenceTrustSection() {
  return (
    <section id="research-trust" className="section-spacing section-muted">
      <div className="container-shell">
        <div className="max-w-2xl">
          <p className="eyebrow">EVIDENCE &amp; TRANSPARENCY</p>
          <h2 className="section-title mt-3">
            A planning assistant, not a booking marketplace.
          </h2>
          <p className="section-description">
            Your trip plan brings together research, itineraries, budget
            estimates, and booking links in one place. PlanMyTravel helps you
            make informed decisions while bookings and payments remain with
            external providers.
          </p>
        </div>

        <div className="mt-10 grid gap-5 md:grid-cols-3">
          {pillars.map((pillar) => {
            const Icon = pillar.icon;

            return (
              <Card key={pillar.title} className="shadow-none">
                <CardHeader className="gap-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="bg-accent-soft text-accent flex size-10 items-center justify-center rounded-xl">
                      <Icon className="size-5" />
                    </span>
                    <Badge variant="outline" className="text-[11px]">
                      {pillar.badge}
                    </Badge>
                  </div>
                  <CardTitle className="mt-2 text-base">
                    {pillar.title}
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <CardDescription className="text-sm leading-6">
                    {pillar.description}
                  </CardDescription>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </div>
    </section>
  );
}
