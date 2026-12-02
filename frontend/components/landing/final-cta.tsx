import Link from 'next/link';
import { ArrowRight, KeyRound } from 'lucide-react';

import { Card, CardContent } from '@/components/ui/card';

export function FinalCtaSection() {
  return (
    <section className="section-spacing">
      <div className="container-shell">
        <Card className="border-border bg-muted/30 overflow-hidden shadow-none">
          <CardContent className="flex flex-col justify-between gap-6 p-8 md:flex-row md:items-center md:p-10">
            <div className="max-w-2xl">
              <p className="eyebrow">READY WHEN YOU ARE</p>
              <h2 className="mt-3 text-2xl font-semibold tracking-tight sm:text-3xl">
                Turn your next destination idea into a plan you can trust.
              </h2>
              <p className="text-muted-foreground mt-2.5 text-sm leading-6 sm:text-base">
                Start planning immediately as a guest, or sign in to save trips
                across devices, generate revocable share links, and manage your
                own Groq and Tavily API keys.
              </p>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-3">
              <Link
                href="/settings/providers"
                className="button-secondary gap-2"
              >
                <KeyRound className="size-4" />
                BYOK settings
              </Link>
              <Link href="/trips/new" className="button-primary">
                Start planning
                <ArrowRight size={16} />
              </Link>
            </div>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
