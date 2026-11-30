'use client';

import * as React from 'react';
import {
  AlertCircle,
  BookOpen,
  ExternalLink,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import type {
  EvidenceCoverageStatus,
  EvidenceRef,
  EvidenceSourceType,
  EvidenceTrustLevel,
  ResearchSource,
} from '@/features/trip-creation/types';
import { cn } from '@/lib/utils';

export function sanitizeCitationUrl(rawUrl?: string | null): string | null {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    const protocol = parsed.protocol.toLowerCase();
    if (protocol !== 'http:' && protocol !== 'https:') return null;
    if (parsed.username || parsed.password) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

export interface ResolvedCitationEntry {
  source: ResearchSource | null;
  safeUrl: string | null;
  citationNumber: number | null;
  ref?: EvidenceRef;
}

export interface SourceContext {
  sourceMap: Map<string, ResearchSource>;
  citationNumberById: Map<string, number>;
  sourceByNumber: Map<number, ResearchSource>;
}

export function buildSourceContext(
  sources?: ResearchSource[] | null
): SourceContext {
  const sourceMap = new Map<string, ResearchSource>();
  const citationNumberById = new Map<string, number>();
  const sourceByNumber = new Map<number, ResearchSource>();
  (sources ?? []).forEach((s, idx) => {
    const num = s.citationNumber ?? idx + 1;
    if (s.id) {
      sourceMap.set(s.id, s);
      citationNumberById.set(s.id, num);
    }
    if (!sourceByNumber.has(num)) {
      sourceByNumber.set(num, s);
    }
  });
  return { sourceMap, citationNumberById, sourceByNumber };
}

export function resolveCitationEntries(options: {
  source?: ResearchSource | null;
  sources?: ResearchSource[];
  evidenceRefs?: EvidenceRef[];
  sourceIds?: string[];
  citationNumbers?: number[];
  sourceMap?: Map<string, ResearchSource>;
  citationNumberById?: Map<string, number>;
  sourceByNumber?: Map<number, ResearchSource>;
}): ResolvedCitationEntry[] {
  const {
    source,
    sources,
    evidenceRefs,
    sourceIds,
    citationNumbers,
    sourceMap,
    citationNumberById,
    sourceByNumber,
  } = options;

  const entries: ResolvedCitationEntry[] = [];
  const seenSourceIds = new Set<string>();

  const pushSource = (src: ResearchSource, ref?: EvidenceRef) => {
    if (seenSourceIds.has(src.id)) {
      if (ref) {
        const existing = entries.find((e) => e.source?.id === src.id);
        if (existing && !existing.ref) existing.ref = ref;
      }
      return;
    }
    seenSourceIds.add(src.id);
    const num =
      ref?.citationNumber ??
      src.citationNumber ??
      citationNumberById?.get(src.id) ??
      null;
    entries.push({
      source: src,
      safeUrl: sanitizeCitationUrl(src.url),
      citationNumber: num,
      ref,
    });
  };

  if (source) {
    pushSource(source, evidenceRefs?.[0]);
  }
  for (const s of sources ?? []) {
    pushSource(
      s,
      evidenceRefs?.find((r) => r.sourceId === s.id)
    );
  }
  for (const ref of evidenceRefs ?? []) {
    if (ref.sourceId) {
      const matched = sourceMap?.get(ref.sourceId);
      if (matched) {
        pushSource(matched, ref);
      }
    }
  }
  for (const sid of sourceIds ?? []) {
    const matched = sourceMap?.get(sid);
    if (matched) {
      pushSource(
        matched,
        evidenceRefs?.find((r) => r.sourceId === sid)
      );
    }
  }
  for (const ref of evidenceRefs ?? []) {
    if (!ref.sourceId && ref.citationNumber != null) {
      const matched = sourceByNumber?.get(ref.citationNumber);
      if (matched) {
        pushSource(matched, ref);
      }
    }
  }
  for (const num of citationNumbers ?? []) {
    const matched = sourceByNumber?.get(num);
    if (matched) {
      pushSource(
        matched,
        evidenceRefs?.find((r) => r.citationNumber === num)
      );
    }
  }

  return entries;
}

function trustBadgeLabel(trust?: EvidenceTrustLevel): string | null {
  switch (trust) {
    case 'high':
      return 'High trust';
    case 'medium':
      return 'Medium trust';
    case 'low':
      return 'Low trust';
    case 'unverified':
      return 'Unverified';
    default:
      return null;
  }
}

function sourceTypeLabel(sourceType?: EvidenceSourceType): string | null {
  switch (sourceType) {
    case 'official_provider':
      return 'Official provider';
    case 'official_tourism':
      return 'Official tourism';
    case 'booking_platform':
      return 'Booking platform';
    case 'encyclopedia':
      return 'Encyclopedia';
    case 'editorial_guide':
      return 'Editorial guide';
    case 'review_platform':
      return 'Review platform';
    case 'blog_or_social':
      return 'Blog / forum';
    default:
      return null;
  }
}

function coverageStatusLabel(status?: EvidenceCoverageStatus): string | null {
  switch (status) {
    case 'verified':
      return 'Verified';
    case 'estimated':
      return 'Estimated';
    case 'unverified':
      return 'Unverified';
    case 'unavailable':
      return 'Unavailable';
    default:
      return null;
  }
}

function formatCitationDate(value?: string | null): string | null {
  if (!value) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

export interface InlineCitationProps {
  source?: ResearchSource;
  sources?: ResearchSource[];
  evidenceRefs?: EvidenceRef[];
  label?: string | number;
  showUnsourcedBadge?: boolean;
  unsourcedLabel?: string;
  unsourcedNote?: string;
  className?: string;
}

export function InlineCitation({
  source,
  sources,
  evidenceRefs,
  label,
  showUnsourcedBadge = false,
  unsourcedLabel = 'Unverified',
  unsourcedNote,
  className,
}: InlineCitationProps) {
  const entries = React.useMemo(
    () => resolveCitationEntries({ source, sources, evidenceRefs }),
    [source, sources, evidenceRefs]
  );

  const primaryRef = evidenceRefs?.find((r) => !r.sourceId) ?? evidenceRefs?.[0];
  const hasAnySource = entries.length > 0;

  if (!hasAnySource) {
    if (!showUnsourcedBadge && !primaryRef?.note) return null;
    const statusText =
      coverageStatusLabel(primaryRef?.status) ?? unsourcedLabel;
    const noteText =
      primaryRef?.note ??
      unsourcedNote ??
      'No direct research source attached; treat as an unverified estimate.';

    return (
      <Popover>
        <PopoverTrigger
          aria-label={`Evidence status: ${statusText}`}
          className={cn(
            'inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-medium align-middle',
            'bg-muted/70 text-muted-foreground hover:bg-muted hover:text-foreground',
            'focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none cursor-pointer transition-colors',
            className
          )}
        >
          <AlertCircle className="size-2.5 shrink-0" />
          <span>{statusText}</span>
        </PopoverTrigger>
        <PopoverContent className="w-72 p-3 text-xs">
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5 font-semibold text-foreground">
              <Sparkles className="size-3.5 text-amber-500" />
              <span>{statusText}</span>
            </div>
            <p className="text-muted-foreground leading-relaxed">{noteText}</p>
          </div>
        </PopoverContent>
      </Popover>
    );
  }

  const labels = entries.map((e, idx) =>
    e.citationNumber != null
      ? String(e.citationNumber)
      : label != null && entries.length === 1
        ? String(label)
        : String(idx + 1)
  );
  const triggerText = `[${labels.join(', ')}]`;
  const ariaTitle = entries
    .map((e) => e.source?.title)
    .filter(Boolean)
    .join(', ');

  return (
    <Popover>
      <PopoverTrigger
        aria-label={`View citation ${triggerText}${ariaTitle ? `: ${ariaTitle}` : ''}`}
        className={cn(
          'inline-flex items-center justify-center font-mono text-[11px] font-semibold tracking-tight align-baseline',
          'mx-0.5 min-h-4 min-w-4 rounded px-1 py-0.5 leading-none',
          'bg-primary/10 text-primary hover:bg-primary/20 dark:bg-primary/20 dark:hover:bg-primary/30',
          'focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none transition-colors cursor-pointer',
          className
        )}
      >
        {triggerText}
      </PopoverTrigger>
      <PopoverContent className="w-80 max-h-96 overflow-y-auto p-3">
        <div className="space-y-2.5">
          {entries.map((entry, idx) => {
            const src = entry.source;
            if (!src) return null;
            const trustLabel = trustBadgeLabel(src.trustLevel);
            const typeLabel =
              sourceTypeLabel(src.sourceType) ?? src.category;
            const retrievedStr = formatCitationDate(
              entry.ref?.retrievedAt ?? src.retrievedAt
            );
            const publishedStr = formatCitationDate(
              entry.ref?.publishedAt ?? src.publishedAt
            );
            const statusStr = coverageStatusLabel(
              entry.ref?.status ??
                (src.verification === 'verified' ? 'verified' : 'estimated')
            );

            return (
              <div
                key={src.id}
                className={cn(
                  'space-y-1.5',
                  idx > 0 && 'border-border border-t pt-2.5'
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
                      <span className="font-mono font-semibold text-foreground">
                        [{entry.citationNumber ?? idx + 1}]
                      </span>
                      <span className="truncate">
                        {src.publisher || src.domain}
                      </span>
                    </div>
                    {entry.safeUrl ? (
                      <a
                        href={entry.safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="group inline-flex items-start gap-1 text-xs font-semibold leading-snug text-foreground hover:text-primary hover:underline"
                      >
                        <span className="line-clamp-2">{src.title}</span>
                        <ExternalLink className="mt-0.5 size-3 shrink-0 opacity-70 group-hover:opacity-100" />
                      </a>
                    ) : (
                      <p className="text-xs font-semibold leading-snug text-foreground">
                        {src.title}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1">
                  {statusStr && (
                    <Badge
                      variant={
                        entry.ref?.status === 'verified' ||
                        src.verification === 'verified'
                          ? 'secondary'
                          : 'outline'
                      }
                      className="h-4 px-1.5 text-[10px]"
                    >
                      {entry.ref?.status === 'verified' ||
                      src.verification === 'verified' ? (
                        <ShieldCheck className="mr-0.5 size-2.5 text-emerald-600 dark:text-emerald-400" />
                      ) : null}
                      {statusStr}
                    </Badge>
                  )}
                  {typeLabel && (
                    <Badge
                      variant="outline"
                      className="h-4 px-1.5 text-[10px] capitalize"
                    >
                      {typeLabel}
                    </Badge>
                  )}
                  {trustLabel && (
                    <Badge
                      variant="outline"
                      className="h-4 px-1.5 text-[10px]"
                    >
                      {trustLabel}
                    </Badge>
                  )}
                </div>

                {entry.ref?.excerpt && (
                  <blockquote className="border-border bg-muted/40 text-muted-foreground rounded border-l-2 px-2 py-1 text-[11px] italic leading-relaxed">
                    <BookOpen className="mr-1 inline size-2.5 align-baseline" />
                    “{entry.ref.excerpt}”
                  </blockquote>
                )}

                {entry.ref?.note && (
                  <p className="text-[11px] text-amber-700 dark:text-amber-300 leading-snug">
                    {entry.ref.note}
                  </p>
                )}

                {(retrievedStr || publishedStr) && (
                  <p className="text-[10px] text-muted-foreground">
                    {publishedStr ? `Published ${publishedStr} · ` : ''}
                    {retrievedStr ? `Checked ${retrievedStr}` : ''}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </PopoverContent>
    </Popover>
  );
}

export interface EntityCitationsProps {
  evidenceRefs?: EvidenceRef[];
  sourceIds?: string[];
  citationNumbers?: number[];
  sourceMap: Map<string, ResearchSource>;
  citationNumberById?: Map<string, number>;
  sourceByNumber?: Map<number, ResearchSource>;
  claimKey?: string;
  showUnsourcedBadge?: boolean;
  unsourcedLabel?: string;
  unsourcedNote?: string;
  className?: string;
}

export function EntityCitations({
  evidenceRefs,
  sourceIds,
  citationNumbers,
  sourceMap,
  citationNumberById,
  sourceByNumber,
  claimKey,
  showUnsourcedBadge = false,
  unsourcedLabel = 'Unverified',
  unsourcedNote,
  className,
}: EntityCitationsProps) {
  const filteredRefs = React.useMemo(() => {
    if (!evidenceRefs || evidenceRefs.length === 0) return [];
    if (!claimKey) return evidenceRefs;
    const exact = evidenceRefs.filter((r) => r.claimKey === claimKey);
    return exact.length > 0 ? exact : evidenceRefs;
  }, [evidenceRefs, claimKey]);

  const entries = React.useMemo(
    () =>
      resolveCitationEntries({
        evidenceRefs: filteredRefs,
        sourceIds,
        citationNumbers,
        sourceMap,
        citationNumberById,
        sourceByNumber,
      }),
    [
      filteredRefs,
      sourceIds,
      citationNumbers,
      sourceMap,
      citationNumberById,
      sourceByNumber,
    ]
  );

  const matchedSources = React.useMemo<ResearchSource[]>(
    () =>
      entries.flatMap((e): ResearchSource[] =>
        e.source
          ? [
              {
                ...e.source,
                citationNumber:
                  e.citationNumber ?? e.source.citationNumber ?? null,
              },
            ]
          : []
      ),
    [entries]
  );

  if (matchedSources.length === 0 && !showUnsourcedBadge) {
    return null;
  }

  return (
    <InlineCitation
      sources={matchedSources}
      evidenceRefs={filteredRefs}
      showUnsourcedBadge={showUnsourcedBadge}
      unsourcedLabel={unsourcedLabel}
      unsourcedNote={unsourcedNote}
      className={className}
    />
  );
}
