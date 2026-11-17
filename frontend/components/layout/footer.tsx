import Link from 'next/link';
import { Compass } from 'lucide-react';

const currentYear = new Date().getFullYear();

export function Footer() {
  return (
    <footer className="border-border border-t">
      <div className="container-shell flex flex-col gap-6 py-10 sm:flex-row sm:items-center sm:justify-between">
        <Link href="/" className="flex items-center gap-2.5">
          <span className="bg-primary flex size-8 items-center justify-center rounded-lg text-white">
            <Compass size={18} />
          </span>
          <span className="font-bold">
            PlanMyTravel<span className="text-accent">.</span>
          </span>
        </Link>

        <p className="text-muted-foreground text-sm">
          Your journey. Thoughtfully planned.
        </p>

        <p className="text-muted-foreground text-xs">
          © {currentYear} PlanMyTravel
        </p>
      </div>
    </footer>
  );
}
