'use client';

import Link from 'next/link';
import { useTheme } from 'next-themes';
import { Compass, Menu, Moon, Sun } from 'lucide-react';
import { useState } from 'react';

export function Navbar() {
  const { theme, setTheme } = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <header className="border-border bg-background/90 sticky top-0 z-50 border-b backdrop-blur-xl">
      <nav className="container-shell flex h-18 items-center justify-between">
        <Link href="/" className="flex items-center gap-2.5">
          <span className="bg-primary flex size-9 items-center justify-center rounded-xl text-white">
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
            onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
            className="icon-button"
          >
            {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
          </button>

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
            <button
              type="button"
              className="button-secondary"
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
            >
              Switch to {theme === 'dark' ? 'light' : 'dark'} mode
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
