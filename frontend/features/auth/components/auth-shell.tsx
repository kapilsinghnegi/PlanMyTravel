'use client';

import type { InputHTMLAttributes, ReactNode } from 'react';
import { useState } from 'react';
import Link from 'next/link';
import { Compass, Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

export function AuthShell({
  children,
  maxWidthClass = 'max-w-md',
}: {
  children: ReactNode;
  maxWidthClass?: string;
}) {
  return (
    <div className="bg-background flex min-h-dvh items-center justify-center px-4 py-10">
      <div className={`w-full ${maxWidthClass} space-y-6`}>
        <div className="flex flex-col items-center text-center">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="bg-accent flex size-10 items-center justify-center rounded-full text-white shadow-xs">
              <Compass size={22} />
            </span>
            <span className="text-xl font-bold tracking-tight">
              PlanMyTravel<span className="text-accent">.</span>
            </span>
          </Link>
        </div>
        {children}
      </div>
    </div>
  );
}

export function GoogleIcon({ className = 'size-4' }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      <path
        fill="#4285F4"
        d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.3 0 6.08-1.09 8.11-2.96l-3.88-3.05c-1.1.74-2.51 1.18-4.23 1.18-3.26 0-6.02-2.2-7-5.16H1.01v3.14C3.05 21.2 7.21 24 12 24Z"
      />
      <path
        fill="#FBBC05"
        d="M5 14.01c-.25-.74-.39-1.54-.39-2.36 0-.82.14-1.62.39-2.36V6.15H1.01A11.98 11.98 0 0 0 0 11.65c0 1.93.46 3.76 1.01 5.5L5 14.01Z"
      />
      <path
        fill="#EA4335"
        d="M12 4.48c1.8 0 3.41.62 4.68 1.84l3.51-3.51C18.07.88 15.3 0 12 0 7.21 0 3.05 2.8 1.01 6.85L5 9.99c.98-2.96 3.74-5.51 7-5.51Z"
      />
    </svg>
  );
}

export function PasswordField({
  id,
  className,
  ...props
}: InputHTMLAttributes<HTMLInputElement>) {
  const [visible, setVisible] = useState(false);

  return (
    <div className="relative">
      <Input
        id={id}
        type={visible ? 'text' : 'password'}
        className={className ? `pr-10 ${className}` : 'pr-10'}
        {...props}
      />
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        aria-label={visible ? 'Hide password' : 'Show password'}
        onClick={() => setVisible((prev) => !prev)}
        className="text-muted-foreground hover:text-foreground absolute top-1/2 right-1 -translate-y-1/2"
      >
        {visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
      </Button>
    </div>
  );
}
