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
            <Globe className="text-muted-foreground size-3.5" />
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
                className="group border-border/40 bg-muted/30 hover:bg-muted/60 hover:border-border/80 flex flex-col gap-1 rounded-lg border p-2.5 transition-colors"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="bg-muted text-muted-foreground flex size-4 shrink-0 items-center justify-center rounded-full font-mono text-[10px] font-semibold">
                      {index + 1}
                    </span>
                    <span className="text-foreground group-hover:text-accent truncate text-xs font-semibold">
                      {source.title}
                    </span>
                  </div>
                  <ExternalLink className="text-muted-foreground size-3 shrink-0 opacity-60 transition-opacity group-hover:opacity-100" />
                </div>

                <div className="text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]">
                  <span className="text-foreground/80 font-medium">
                    {source.domain}
                  </span>
                  <span>·</span>
                  <Badge
                    variant="outline"
                    className="h-4 px-1 py-0 text-[10px]"
                  >
                    {sourceCategoryLabel(source.category)}
                  </Badge>
                  <Badge
                    variant={
                      source.verification === 'verified'
                        ? 'secondary'
                        : 'outline'
                    }
                    className="flex h-4 items-center gap-0.5 px-1 py-0 text-[10px]"
                  >
                    {source.verification === 'verified' && (
                      <ShieldCheck className="size-2 text-emerald-600 dark:text-emerald-400" />
                    )}
                    {researchVerificationLabel(source.verification)}
                  </Badge>
                  {source.retrievedAt && (
                    <>
                      <span>·</span>
                      <span>
                        retrieved {formatResearchDate(source.retrievedAt)}
                      </span>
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
