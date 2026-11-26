import * as React from 'react';
import type { VariantProps } from 'class-variance-authority';

import { Button, buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export type SuggestionsProps = React.ComponentProps<'div'>;

export function Suggestions({
  className,
  children,
  ...props
}: SuggestionsProps) {
  return (
    <div
      data-slot="suggestions"
      className={cn(
        'scrollbar-none scroll-fade-x flex gap-2 overflow-x-auto overscroll-x-contain py-1',
        className
      )}
      {...props}
    >
      {children}
    </div>
  );
}

export type SuggestionProps = Omit<
  React.ComponentProps<typeof Button>,
  'onClick' | 'variant' | 'size'
> &
  VariantProps<typeof buttonVariants> & {
    suggestion: string;
    onClick?: (suggestion: string) => void;
  };

export function Suggestion({
  suggestion,
  onClick,
  className,
  variant = 'outline',
  size = 'sm',
  children,
  ...props
}: SuggestionProps) {
  return (
    <Button
      type="button"
      data-slot="suggestion"
      variant={variant}
      size={size}
      className={cn('shrink-0 rounded-full', className)}
      onClick={() => onClick?.(suggestion)}
      {...props}
    >
      {children ?? suggestion}
    </Button>
  );
}
