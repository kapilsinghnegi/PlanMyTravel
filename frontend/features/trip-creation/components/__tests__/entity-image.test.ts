import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  EntityImage,
  ExternalLinksBar,
  isNextImageCompatibleHost,
  sanitizeSafeImageUrl,
  sanitizeSafeWebUrl,
} from '../entity-image';

describe('EntityImage security & rendering helpers', () => {
  it('validates safe HTTPS image hosts and rejects unsafe schemes and stock/thumbnail hosts', () => {
    expect(
      sanitizeSafeImageUrl(
        'https://upload.wikimedia.org/wikipedia/commons/a/a1/Hawa_Mahal.jpg'
      )
    ).toBe('https://upload.wikimedia.org/wikipedia/commons/a/a1/Hawa_Mahal.jpg');
    expect(sanitizeSafeImageUrl('http://upload.wikimedia.org/pic.jpg')).toBeNull();
    expect(sanitizeSafeImageUrl('javascript:alert(1)')).toBeNull();
    expect(sanitizeSafeImageUrl('data:image/png;base64,AAAA')).toBeNull();
    expect(sanitizeSafeImageUrl('https://localhost/secret.jpg')).toBeNull();
    expect(sanitizeSafeImageUrl('https://127.0.0.1/internal.jpg')).toBeNull();
    expect(
      sanitizeSafeImageUrl('https://encrypted-tbn0.gstatic.com/images?q=tbn:test')
    ).toBeNull();
    expect(sanitizeSafeImageUrl('https://images.unsplash.com/photo-123')).toBeNull();
  });

  it('identifies Next.js configured Wikimedia hosts', () => {
    expect(
      isNextImageCompatibleHost(
        'https://upload.wikimedia.org/wikipedia/commons/1/11/Pic.jpg'
      )
    ).toBe(true);
    expect(
      isNextImageCompatibleHost('https://commons.wikimedia.org/wiki/File:Pic.jpg')
    ).toBe(true);
    expect(isNextImageCompatibleHost('https://example.org/pic.jpg')).toBe(false);
    expect(sanitizeSafeWebUrl('javascript:void(0)')).toBeNull();
  });

  it('collapses cleanly to empty output when image is absent or unsafe', () => {
    expect(
      renderToStaticMarkup(
        React.createElement(EntityImage, { imageUrl: null, alt: 'Missing' })
      )
    ).toBe('');
    expect(
      renderToStaticMarkup(
        React.createElement(EntityImage, {
          imageUrl: 'javascript:alert(1)',
          alt: 'Unsafe',
        })
      )
    ).toBe('');
  });

  it('renders verified image with alt text, source attribution link, and license link', () => {
    const html = renderToStaticMarkup(
      React.createElement(EntityImage, {
        imageUrl: 'https://upload.wikimedia.org/wikipedia/commons/2/22/Amber.jpg',
        sourceName: 'Wikimedia Commons',
        sourceUrl: 'https://commons.wikimedia.org/wiki/File:Amber.jpg',
        attribution: 'Photographer',
        license: 'CC BY-SA 4.0',
        licenseUrl: 'https://creativecommons.org/licenses/by-sa/4.0',
        alt: 'Amber Fort Jaipur',
      })
    );
    expect(html).toContain('alt="Amber Fort Jaipur"');
    expect(html).toContain('Wikimedia Commons');
    expect(html).toContain('CC BY-SA 4.0');
    expect(html).toContain('https://commons.wikimedia.org/wiki/File:Amber.jpg');
    expect(html).toContain('https://creativecommons.org/licenses/by-sa/4.0');
  });

  it('renders Google Images link and filters unsafe provider URLs in ExternalLinksBar', () => {
    const html = renderToStaticMarkup(
      React.createElement(ExternalLinksBar, {
        imageSearchUrl: 'https://www.google.com/search?tbm=isch&q=Hawa+Mahal+Jaipur',
        links: [
          {
            label: 'Official',
            url: 'https://tourism.rajasthan.gov.in',
            provider: 'Rajasthan Tourism',
          },
          {
            label: 'Evil',
            url: 'javascript:alert(1)',
            provider: 'XSS',
          },
        ],
      })
    );
    expect(html).toContain('Google Images');
    expect(html).toContain('https://www.google.com/search?tbm=isch&amp;q=Hawa+Mahal+Jaipur');
    expect(html).toContain('https://tourism.rajasthan.gov.in');
    expect(html).not.toContain('javascript:');
  });
});
