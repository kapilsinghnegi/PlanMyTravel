'use client';

import Image from 'next/image';
import { useState } from 'react';
import { ExternalLink as ExternalLinkIcon, ImageIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import type { DataConfidence, ExternalLink, ImageMetadata } from '../types/trip-profile';
import { dataConfidenceLabel } from '../services/research-mapping';
import { cn } from '@/lib/utils';

const NEXT_IMAGE_COMPATIBLE_HOSTS = new Set([
  'upload.wikimedia.org',
  'thumb.wikimedia.org',
  'commons.wikimedia.org',
]);

const BLOCKED_THUMBNAIL_HOST_PATTERNS = [
  'gstatic.com',
  'googleusercontent.com',
  'images.unsplash.com',
  'images.pexels.com',
];

/**
 * Validates that a remote image URL uses HTTPS on a non-local public host and
 * is not a temporary Google thumbnail or unattributed stock URL.
 */
export function sanitizeSafeImageUrl(rawUrl?: string | null): string | null {
  if (!rawUrl) return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'https:') {
      return null;
    }
    const host = parsed.hostname.toLowerCase();
    if (
      !host ||
      host === 'localhost' ||
      host === '127.0.0.1' ||
      host === '0.0.0.0' ||
      host === '::1' ||
      host.endsWith('.local') ||
      host.endsWith('.internal') ||
      BLOCKED_THUMBNAIL_HOST_PATTERNS.some(
        (blocked) => host === blocked || host.endsWith(`.${blocked}`)
      )
    ) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export function sanitizeSafeWebUrl(rawUrl?: string | null): string | null {
  if (!rawUrl) return null;
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export function isNextImageCompatibleHost(url: string): boolean {
  try {
    const parsed = new URL(url);
    return NEXT_IMAGE_COMPATIBLE_HOSTS.has(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

interface EntityImageProps {
  image?: ImageMetadata | null;
  imageUrl?: string | null;
  attribution?: string | null;
  sourceName?: string | null;
  sourceUrl?: string | null;
  license?: string | null;
  licenseUrl?: string | null;
  altText?: string | null;
  alt: string;
  sizes?: string;
  compact?: boolean;
  className?: string;
}

/**
 * Renders a verified entity image with licensing attribution when present.
 * Collapses cleanly to nothing when no verified image URL is available, fails validation, or fails loading.
 */
export function EntityImage({
  image,
  imageUrl,
  attribution,
  sourceName,
  sourceUrl,
  license,
  licenseUrl,
  altText,
  alt,
  sizes,
  compact = false,
  className,
}: EntityImageProps) {
  const [failed, setFailed] = useState(false);
  const safeUrl = sanitizeSafeImageUrl(image?.imageUrl ?? imageUrl ?? null);
  const resolvedAttr = image?.attribution ?? attribution ?? null;
  const resolvedSource = image?.sourceName ?? sourceName ?? null;
  const safeSourceUrl = sanitizeSafeWebUrl(image?.sourceUrl ?? sourceUrl ?? null);
  const resolvedLicense = image?.license ?? license ?? null;
  const safeLicenseUrl = sanitizeSafeWebUrl(image?.licenseUrl ?? licenseUrl ?? null);
  const resolvedAlt = (image?.altText ?? altText ?? alt).trim() || alt;

  if (!safeUrl || failed) {
    return null;
  }

  const badgeTitle = [resolvedAttr, resolvedLicense].filter(Boolean).join(' · ') || undefined;
  const badgeLabel = resolvedSource ?? (resolvedLicense ? resolvedLicense : 'Licensed image');

  return (
    <div
      className={cn(
        'bg-muted border-border/50 relative overflow-hidden rounded-md border',
        className
      )}
    >
      {isNextImageCompatibleHost(safeUrl) ? (
        <Image
          src={safeUrl}
          alt={resolvedAlt}
          fill
          sizes={sizes ?? '(max-width: 768px) 100vw, 320px'}
          className="object-cover"
          onError={() => setFailed(true)}
        />
      ) : (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img
          src={safeUrl}
          alt={resolvedAlt}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      )}
      {(resolvedAttr || resolvedSource || resolvedLicense) && (
        <div
          className={cn(
            'bg-background/85 text-foreground absolute right-1 bottom-1 flex max-w-[calc(100%-0.5rem)] items-center gap-1 rounded shadow-xs backdrop-blur-sm',
            compact ? 'px-1 py-0.5 text-[9px] leading-none' : 'px-1.5 py-0.5 text-[10px]'
          )}
        >
          {compact ? (
            safeSourceUrl ? (
              <a
                href={safeSourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={badgeTitle ?? badgeLabel}
                className="hover:text-primary block max-w-full truncate underline-offset-2 hover:underline"
              >
                {resolvedLicense ?? 'Source'}
              </a>
            ) : (
              <span title={badgeTitle ?? badgeLabel} className="block max-w-full truncate">
                {resolvedLicense ?? 'Source'}
              </span>
            )
          ) : (
            <>
              {safeSourceUrl ? (
                <a
                  href={safeSourceUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={badgeTitle}
                  className="hover:text-primary min-w-0 truncate underline-offset-2 hover:underline"
                >
                  {badgeLabel}
                </a>
              ) : (
                <span title={badgeTitle} className="min-w-0 truncate">
                  {badgeLabel}
                </span>
              )}
              {resolvedLicense && safeLicenseUrl && resolvedSource && (
                <a
                  href={safeLicenseUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={`License: ${resolvedLicense}`}
                  className="text-muted-foreground hover:text-foreground shrink-0 underline-offset-2 hover:underline"
                >
                  ({resolvedLicense})
                </a>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

interface ExternalLinksBarProps {
  links?:
    | ExternalLink[]
    | Array<{
        label: string;
        url: string;
        provider: string;
        linkType?: string;
        link_type?: string;
        availabilityNote?: string | null;
        isSearchLink?: boolean;
      }>;
  informationalLinks?: ExternalLink[];
  imageSearchUrl?: string | null;
  showUnavailableNote?: boolean;
  className?: string;
}

function linkTypeShortBadge(linkType?: string): string | null {
  switch (linkType) {
    case 'direct_booking':
      return 'Book';
    case 'official_provider':
      return 'Official';
    case 'search_results':
    case 'search':
      return 'Search';
    default:
      return null;
  }
}

export function ExternalLinksBar({
  links,
  informationalLinks,
  imageSearchUrl,
  showUnavailableNote = false,
  className,
}: ExternalLinksBarProps) {
  const safeImageSearchUrl = sanitizeSafeWebUrl(imageSearchUrl);
  const safeLinks = (links ?? [])
    .map((link) => {
      const safe = sanitizeSafeWebUrl(link.url);
      if (!safe) return null;
      const lt =
        ('linkType' in link ? link.linkType : undefined) ??
        ('link_type' in link ? link.link_type : undefined);
      if (lt === 'informational' || lt === 'unavailable') {
        return null;
      }
      return { ...link, url: safe, resolvedType: lt };
    })
    .filter((l): l is NonNullable<typeof l> => l !== null);

  const safeInfoLinks = (informationalLinks ?? [])
    .map((link) => {
      const safe = sanitizeSafeWebUrl(link.url);
      return safe ? { ...link, url: safe } : null;
    })
    .filter((l): l is NonNullable<typeof l> => l !== null);

  const hasLinks =
    safeLinks.length > 0 ||
    safeInfoLinks.length > 0 ||
    Boolean(safeImageSearchUrl) ||
    showUnavailableNote;
  if (!hasLinks) {
    return null;
  }

  return (
    <div className={cn('flex flex-wrap items-center gap-1.5', className)}>
      {safeImageSearchUrl && (
        <a
          href={safeImageSearchUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="border-border bg-background hover:bg-muted text-muted-foreground hover:text-foreground inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors"
        >
          <ImageIcon className="size-3" />
          Google Images
        </a>
      )}
      {safeLinks.slice(0, 4).map((link) => {
        const badgeText = linkTypeShortBadge(link.resolvedType);
        return (
          <a
            key={`${link.provider}-${link.url}`}
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            title={
              link.availabilityNote ??
              (link.isSearchLink
                ? 'Search results — confirm live availability and rates on provider site'
                : 'Opens external provider website in a new tab')
            }
            className="border-border bg-background hover:bg-muted text-muted-foreground hover:text-foreground inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors"
          >
            <ExternalLinkIcon className="size-3" />
            {link.label}
            {badgeText && (
              <span className="text-muted-foreground/80 text-[10px]">
                ({badgeText})
              </span>
            )}
          </a>
        );
      })}
      {showUnavailableNote && safeLinks.length === 0 && (
        <span className="text-muted-foreground text-[11px] italic">
          Booking link unavailable
        </span>
      )}
      {safeInfoLinks.slice(0, 2).map((info) => (
        <a
          key={`info-${info.provider}-${info.url}`}
          href={info.url}
          target="_blank"
          rel="noopener noreferrer"
          title="Informational travel reference — not a booking link"
          className="border-border/60 bg-muted/30 hover:bg-muted text-muted-foreground inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors"
        >
          <ExternalLinkIcon className="size-3" />
          {info.label} (Info)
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
  const variant = confidence === 'verified' ? 'secondary' : 'outline';

  return (
    <Badge variant={variant} className="text-[10px] font-normal">
      {label}
    </Badge>
  );
}
