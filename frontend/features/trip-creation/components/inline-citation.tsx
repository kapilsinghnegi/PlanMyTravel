'use client';

import { ExternalLink, Globe, ShieldCheck } from 'lucide-react';

import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from '@/components/ui/hover-card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  formatResearchDate,
  researchVerificationLabel,
  sourceCategoryLabel,
} from '@/features/trip-creation/services/research-mapping';
import type { ResearchSource } from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

interface InlineCitationProps {
  source: ResearchSource;
  label?: string | number;
  className?: string;
}

export function InlineCitation({
  source,
  label,
  className,
}: InlineCitationProps) {
  const displayLabel = label ?? source.id.replace(/^s/i, '');

  return (
    <HoverCard>
      <HoverCardTrigger
        className={cn(
          'inline-flex items-center justify-center font-mono text-[11px] font-semibold tracking-tight',
          'mx-0.5 h-4 min-w-4 px-1 rounded bg-muted/80 hover:bg-muted text-muted-foreground hover:text-foreground',
          'transition-colors align-baseline border border-border/40 select-none cursor-pointer',
          className
        )}
        aria-label={`Source citation: ${source.title}`}
      >
        {displayLabel}
      </HoverCardTrigger>
      <HoverCardContent
        side="top"
        align="start"
        className="w-80 p-3 shadow-md rounded-xl"
      >
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground truncate">
              <Globe className="size-3.5 shrink-0" />
              <span className="truncate font-medium">{source.domain}</span>
            </span>
            <div className="flex items-center gap-1">
              <Badge variant="outline" className="text-[10px] px-1.5 py-0 h-4">
                {sourceCategoryLabel(source.category)}
              </Badge>
              <Badge
                variant={source.verification === 'verified' ? 'secondary' : 'outline'}
                className="text-[10px] px-1.5 py-0 h-4 flex items-center gap-0.5"
              >
                {source.verification === 'verified' && (
                  <ShieldCheck className="size-2.5 text-emerald-600 dark:text-emerald-400" />
                )}
                {researchVerificationLabel(source.verification)}
              </Badge>
            </div>
          </div>

          <p className="text-xs font-semibold text-foreground line-clamp-2 leading-snug">
            {source.title}
          </p>

          <div className="flex items-center justify-between pt-1 border-t border-border/50 text-[11px] text-muted-foreground">
            <span>
              {source.retrievedAt ? `Retrieved ${formatResearchDate(source.retrievedAt)}` : 'Verified'}
            </span>
            <Button
              variant="ghost"
              size="xs"
              render={
                <a
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`Visit source ${source.title} (opens in new tab)`}
                />
              }
              className="h-6 text-xs gap-1 px-1.5 text-accent hover:text-accent-foreground"
            >
              Visit source
              <ExternalLink className="size-3" />
            </Button>
          </div>
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}
