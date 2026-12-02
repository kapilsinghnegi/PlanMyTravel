'use client';

import Link from 'next/link';
import { useTheme } from 'next-themes';
import { Compass, Menu, Moon, Sun, X } from 'lucide-react';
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
      <nav
        aria-label="Primary navigation"
        className="container-shell flex h-18 items-center justify-between"
      >
        <Link href="/" className="flex items-center gap-2.5">
          <span className="bg-accent flex size-9 items-center justify-center rounded-full text-white">
            <Compass size={21} />
          </span>
          <span className="text-lg font-bold tracking-tight">
            PlanMyTravel<span className="text-accent">.</span>
          </span>
        </Link>

        <div className="hidden items-center gap-6 whitespace-nowrap lg:flex">
          <Link className="nav-link" href="/#product-preview">
            Preview
          </Link>
          <Link className="nav-link" href="/how-it-works">
            How it works
          </Link>
          <Link className="nav-link" href="/#features">
            Features
          </Link>
          <Link className="nav-link" href="/#research-trust">
            Research &amp; Trust
          </Link>
        </div>

        <div className="hidden shrink-0 items-center gap-3 whitespace-nowrap lg:flex">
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
          aria-controls="mobile-nav-menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen(!menuOpen)}
          className="icon-button lg:hidden"
        >
          {menuOpen ? <X size={21} /> : <Menu size={21} />}
        </button>
      </nav>

      {menuOpen && (
        <div
          id="mobile-nav-menu"
          className="border-border border-t px-6 py-4 lg:hidden"
        >
          <div className="container-shell flex flex-col gap-4">
            <a href="#product-preview" onClick={() => setMenuOpen(false)}>
              Preview
            </a>
            <a href="#how-it-works" onClick={() => setMenuOpen(false)}>
              How it works
            </a>
            <a href="#destinations" onClick={() => setMenuOpen(false)}>
              Explore
            </a>
            <a href="#features" onClick={() => setMenuOpen(false)}>
              Features
            </a>
            <a href="#research-trust" onClick={() => setMenuOpen(false)}>
              Research &amp; Trust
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
            <Link
              href="/trips/new"
              className="button-primary w-full justify-center"
              onClick={() => setMenuOpen(false)}
            >
              Start planning
            </Link>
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
