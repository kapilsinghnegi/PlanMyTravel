import type { MetadataRoute } from 'next';

const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL?.replace(/\/+$/, '') ||
  'https://planmytravel.app';

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: '*',
      allow: ['/', '/how-it-works'],
      disallow: ['/trips', '/my-trips', '/settings', '/shared', '/api'],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
