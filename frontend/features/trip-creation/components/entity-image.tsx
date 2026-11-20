'use client';

import { useState } from 'react';
import { ExternalLink as ExternalLinkIcon, ImageIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import type { DataConfidence, ExternalLink, ImageMetadata } from '../types/trip-profile';
import { dataConfidenceLabel } from '../services/research-mapping';
import { cn } from '@/lib/utils';

interface EntityImageProps {
  image?: ImageMetadata | null;
  imageUrl?: string | null;
  attribution?: string | null;
  sourceName?: string | null;
  alt: string;
  className?: string;
}

/**
 * Renders a verified entity image with licensing attribution when present.
 * Collapses cleanly to nothing when no verified image URL is available or loading fails.
 */
export function EntityImage({
  image,
  imageUrl,
  attribution,
  sourceName,
  alt,
  className,
}: EntityImageProps) {
  const [failed, setFailed] = useState(false);
  const resolvedUrl = image?.imageUrl ?? imageUrl ?? null;
  const resolvedAttr = image?.attribution ?? attribution ?? null;
  const resolvedSource = image?.sourceName ?? sourceName ?? null;

  if (!resolvedUrl || failed) {
    return null;
  }

  return (
    <div className={cn('relative overflow-hidden rounded-md bg-muted', className)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={resolvedUrl}
        alt={alt}
        className="h-full w-full object-cover"
        onError={() => setFailed(true)}
      />
      {(resolvedAttr || resolvedSource) && (
        <span
          title={resolvedAttr ?? undefined}
          className="bg-background/85 text-foreground absolute bottom-1.5 right-1.5 rounded px-1.5 py-0.5 text-[10px] backdrop-blur-sm"
        >
          {resolvedSource ?? 'Licensed image'}
        </span>
      )}
    </div>
  );
}

interface ExternalLinksBarProps {
  links?: ExternalLink[] | Array<{ label: string; url: string; provider: string }>;
  imageSearchUrl?: string | null;
  className?: string;
}

export function ExternalLinksBar({
  links,
  imageSearchUrl,
  className,
}: ExternalLinksBarProps) {
  const hasLinks = (links && links.length > 0) || Boolean(imageSearchUrl);
  if (!hasLinks) {
    return null;
  }

  return (
    <div className={cn('flex flex-wrap items-center gap-1.5', className)}>
      {imageSearchUrl && (
        <a
          href={imageSearchUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="border-border bg-background hover:bg-muted text-muted-foreground hover:text-foreground inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors"
        >
          <ImageIcon className="size-3" />
          Google Images
        </a>
      )}
      {links?.slice(0, 4).map((link) => (
        <a
          key={`${link.provider}-${link.url}`}
          href={link.url}
          target="_blank"
          rel="noopener noreferrer"
          title="Opens external provider website in a new tab"
          className="border-border bg-background hover:bg-muted text-muted-foreground hover:text-foreground inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors"
        >
          <ExternalLinkIcon className="size-3" />
          {link.label}
        </a>
      ))}
    </div>
  );
}

export function ConfidenceBadge({
  confidence,
}: {
  confidence?: DataConfidence | string | null;
}) {
  if (!confidence) return null;
  const label = dataConfidenceLabel(confidence);
  const variant =
    confidence === 'verified'
      ? 'secondary'
      : confidence === 'unknown' || confidence === 'outdated_possible'
        ? 'outline'
        : 'outline';

  return (
    <Badge variant={variant} className="text-[10px] font-normal">
      {label}
    </Badge>
  );
}
