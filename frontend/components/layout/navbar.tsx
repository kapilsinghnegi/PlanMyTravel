'use client';

import Link from 'next/link';
import { useTheme } from 'next-themes';
import { Compass, Menu, Moon, Sun } from 'lucide-react';
import { useState, useSyncExternalStore } from 'react';
import { getStoredGuestSessionId } from '@/features/trip-creation/services/trip-api';
import { authClient } from '@/lib/auth/client';

const noopSubscribe = () => () => {};

export function Navbar() {
  const { resolvedTheme, setTheme } = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const { data: sessionData } = authClient.useSession();
  const mounted = useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false
  );
  const isDark = mounted && resolvedTheme === 'dark';
  const isAuthenticated = Boolean(sessionData?.user);
  const hasSession =
    isAuthenticated || (mounted && Boolean(getStoredGuestSessionId()));
  const myTripsHref = hasSession ? '/my-trips' : '/login?next=%2Fmy-trips';

  return (
    <header className="border-border bg-background/90 sticky top-0 z-40 border-b backdrop-blur-xl">
      <nav className="container-shell flex h-18 items-center justify-between">
        <Link href="/" className="flex items-center gap-2.5">
          <span className="bg-accent flex size-9 items-center justify-center rounded-xl text-white">
            <Compass size={21} />
          </span>
          <span className="text-lg font-bold tracking-tight">
            PlanMyTravel<span className="text-accent">.</span>
          </span>
        </Link>

        <div className="hidden items-center gap-8 md:flex">
          <a className="nav-link" href="#how-it-works">
            How it works
          </a>
          <a className="nav-link" href="#destinations">
            Explore
          </a>
          <a className="nav-link" href="#features">
            Features
          </a>
        </div>

        <div className="hidden items-center gap-3 md:flex">
          <button
            type="button"
            aria-label="Toggle theme"
            disabled={!mounted}
            onClick={() => setTheme(isDark ? 'light' : 'dark')}
            className="icon-button"
          >
            {!mounted ? (
              <span className="inline-block size-4.5" />
            ) : isDark ? (
              <Sun size={18} />
            ) : (
              <Moon size={18} />
            )}
          </button>

          {isAuthenticated ? (
            <Link href={myTripsHref} className="nav-link">
              My Trips
            </Link>
          ) : (
            <Link href="/login?next=%2Fmy-trips" className="nav-link">
              Sign in
            </Link>
          )}

          <Link href="/trips/new" className="button-primary">
            Start planning
          </Link>
        </div>

        <button
          type="button"
          aria-label="Toggle navigation menu"
          onClick={() => setMenuOpen(!menuOpen)}
          className="icon-button md:hidden"
        >
          <Menu size={21} />
        </button>
      </nav>

      {menuOpen && (
        <div className="border-border border-t px-6 py-4 md:hidden">
          <div className="container-shell flex flex-col gap-4">
            <a href="#how-it-works" onClick={() => setMenuOpen(false)}>
              How it works
            </a>
            <a href="#destinations" onClick={() => setMenuOpen(false)}>
              Explore
            </a>
            <a href="#features" onClick={() => setMenuOpen(false)}>
              Features
            </a>

            {isAuthenticated ? (
              <Link href={myTripsHref} onClick={() => setMenuOpen(false)}>
                My Trips
              </Link>
            ) : (
              <Link
                href="/login?next=%2Fmy-trips"
                onClick={() => setMenuOpen(false)}
              >
                Sign in
              </Link>
            )}
            <button
              type="button"
              className="button-secondary"
              disabled={!mounted}
              onClick={() => setTheme(isDark ? 'light' : 'dark')}
            >
              Switch to {isDark ? 'light' : 'dark'} mode
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
