'use client';

import { Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface QuickRepliesProps {
  suggestions: string[];
  onSelect: (value: string) => void;
  disabled?: boolean;
  className?: string;
}

export function QuickReplies({
  suggestions,
  onSelect,
  disabled,
  className,
}: QuickRepliesProps) {
  if (suggestions.length === 0) {
    return null;
  }

  return (
    <div
      role="group"
      aria-label="Suggested responses"
      className={cn(
        'flex w-full min-w-0 items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none',
        className
      )}
    >
      {suggestions.map((reply) => (
        <Button
          key={reply}
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled}
          onClick={() => onSelect(reply)}
          className="h-8 shrink-0 rounded-full px-3 text-xs font-normal transition-all hover:border-accent/40 hover:bg-accent/10 hover:text-accent disabled:pointer-events-none disabled:opacity-50"
        >
          <Sparkles className="size-3 text-accent shrink-0" />
          <span className="whitespace-nowrap">{reply}</span>
        </Button>
      ))}
    </div>
  );
}

export { QuickReplies as Suggestions };
