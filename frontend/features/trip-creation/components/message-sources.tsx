'use client';

import { useMemo, useState } from 'react';
import { ExternalLink, Globe, ShieldCheck } from 'lucide-react';

import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace';
import { Badge } from '@/components/ui/badge';
import {
  formatResearchDate,
  researchVerificationLabel,
  sourceCategoryLabel,
} from '@/features/trip-creation/services/research-mapping';
import type { ResearchSource } from '@/features/trip-creation/types';

interface MessageSourcesProps {
  sources?: ResearchSource[];
  defaultOpen?: boolean;
}

export function MessageSources({
  sources = [],
  defaultOpen = false,
}: MessageSourcesProps) {
  const [open, setOpen] = useState(defaultOpen);

  const deduplicated = useMemo(() => {
    if (!sources || sources.length === 0) return [];
    const seenUrls = new Set<string>();
    const unique: ResearchSource[] = [];
    for (const source of sources) {
      const normalized = source.url.trim().toLowerCase().replace(/\/$/, '');
      if (seenUrls.has(normalized)) continue;
      seenUrls.add(normalized);
      unique.push(source);
    }
    return unique;
  }, [sources]);

  if (deduplicated.length === 0) {
    return null;
  }

  const count = deduplicated.length;

  return (
    <Trace className="mt-2 w-full">
      <TraceCollapsible open={open} onOpenChange={setOpen}>
        <TraceCollapsibleTrigger>
          <TraceLine>
            <Globe className="size-3.5 text-muted-foreground" />
            <TraceTitle className="text-xs font-medium">
              Used {count} {count === 1 ? 'source' : 'sources'}
            </TraceTitle>
            <TraceDescription className="text-xs">
              {open ? 'Hide sources' : 'Show details'}
            </TraceDescription>
          </TraceLine>
        </TraceCollapsibleTrigger>

        <TraceCollapsibleContent className="space-y-2 pt-1 pb-1">
          <div className="grid gap-2">
            {deduplicated.map((source, index) => (
              <a
                key={source.id || index}
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                className="group flex flex-col gap-1 rounded-lg border border-border/40 bg-muted/30 p-2.5 transition-colors hover:bg-muted/60 hover:border-border/80"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="flex size-4 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-mono font-semibold text-muted-foreground">
                      {index + 1}
                    </span>
                    <span className="truncate text-xs font-semibold text-foreground group-hover:text-accent">
                      {source.title}
                    </span>
                  </div>
                  <ExternalLink className="size-3 shrink-0 text-muted-foreground opacity-60 transition-opacity group-hover:opacity-100" />
                </div>

                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
                  <span className="font-medium text-foreground/80">{source.domain}</span>
                  <span>·</span>
                  <Badge variant="outline" className="text-[10px] px-1 py-0 h-4">
                    {sourceCategoryLabel(source.category)}
                  </Badge>
                  <Badge
                    variant={source.verification === 'verified' ? 'secondary' : 'outline'}
                    className="text-[10px] px-1 py-0 h-4 flex items-center gap-0.5"
                  >
                    {source.verification === 'verified' && (
                      <ShieldCheck className="size-2 text-emerald-600 dark:text-emerald-400" />
                    )}
                    {researchVerificationLabel(source.verification)}
                  </Badge>
                  {source.retrievedAt && (
                    <>
                      <span>·</span>
                      <span>retrieved {formatResearchDate(source.retrievedAt)}</span>
                    </>
                  )}
                </div>
              </a>
            ))}
          </div>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  );
}
