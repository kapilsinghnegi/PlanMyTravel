import Link from 'next/link';
import { Compass } from 'lucide-react';

const currentYear = new Date().getFullYear();

export function Footer() {
  return (
    <footer className="border-border border-t">
      <div className="container-shell flex flex-col gap-6 py-10">
        <div className="flex flex-col gap-6 md:flex-row md:items-center md:justify-between">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="bg-accent flex size-8 items-center justify-center rounded-full text-white">
              <Compass size={18} />
            </span>
            <span className="font-bold">
              PlanMyTravel<span className="text-accent">.</span>
            </span>
          </Link>

          <nav
            aria-label="Footer navigation"
            className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs font-medium"
          >
            <Link href="/how-it-works" className="nav-link">
              How It Works
            </Link>
            <Link href="/trips/new" className="nav-link">
              Create a new trip
            </Link>
            <Link href="/my-trips" className="nav-link">
              My Trips
            </Link>
            <Link href="/settings/providers" className="nav-link">
              BYOK Settings
            </Link>
            <Link href="/login" className="nav-link">
              Sign in
            </Link>
            <Link href="/register" className="nav-link">
              Create account
            </Link>
          </nav>

          <p className="text-muted-foreground text-xs">
            © {currentYear} PlanMyTravel
          </p>
        </div>

        <p className="text-muted-foreground border-border border-t pt-5 text-xs leading-5">
          PlanMyTravel is an AI travel planning assistant. Estimated prices,
          research notes, and external links are informational; external
          provider websites handle all bookings, live availability, and
          payments.
        </p>
      </div>
    </footer>
  );
}
