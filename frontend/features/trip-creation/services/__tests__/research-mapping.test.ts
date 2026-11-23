import { describe, expect, it } from 'vitest';
import type { ApiResearchContent, ApiResearchResponse } from '../../types/api';
import {
  apiResearchToResult,
  formatPriceSourceLabel,
  formatPricingBasisLabel,
  formatResearchDate,
  formatResearchMoney,
  isResearchActive,
  isResearchOutdated,
  mapResearchJob,
  mapResearchResponse,
  priceStatusLabel,
  researchStatusLabel,
  researchViewState,
  sourceCategoryLabel,
  googleImagesSearchUrl,
} from '../research-mapping';

function content(): ApiResearchContent {
  return {
    destination: 'Japan',
    overview: 'A varied trip through Japan.',
    highlights: ['Rail travel'],
    insights: [{ title: 'Seasonality', detail: 'Spring is mild.' }],
    attractions: [
      {
        name: 'Fushimi Inari',
        category: 'Culture',
        description: 'Shrine walk.',
        location: 'Kyoto',
        estimated_duration: '2 hours',
        price_note: 'Free',
        best_time: 'Early morning',
        source_ids: ['s1'],
      },
    ],
    local_experiences: [
      {
        name: 'Tea Ceremony in Uji',
        category: 'Culture',
        description: 'Authentic matcha experience.',
        price_note: 'From JPY 2,500',
        best_for: 'Culture lovers',
        source_ids: ['s1'],
      },
    ],
    transportation: {
      overview: 'Rail is the backbone.',
      options: [
        {
          mode: 'Train',
          description: 'Frequent services.',
          cost_estimate: 'Estimated JPY 3,000',
          tips: 'Book ahead.',
          source_ids: ['s1'],
        },
      ],
    },
    accommodation: {
      overview: 'Stay near stations.',
      areas: [
        {
          name: 'Kyoto Station',
          description: 'Convenient for rail.',
          price_range: 'Estimated USD 120',
          best_for: 'First-time visitors',
          source_ids: ['s1'],
        },
      ],
    },
    practical_info: {
      visa: 'Depends on nationality.',
      safety: 'Safe.',
      health: null,
      money: 'Cards accepted widely.',
      connectivity: 'Good.',
      local_customs: 'Remove shoes indoors.',
      best_time_to_visit: 'Spring.',
      packing: 'Comfortable shoes.',
      source_ids: ['s1'],
    },
    budget: {
      currency: 'USD',
      total_estimate: 2000,
      per_person_estimate: 1000,
      breakdown: [{ category: 'Transport', amount: 500, note: 'Rail pass' }],
      notes: ['Estimates only.'],
      stated_budget: { amount: 2500, currency: 'USD', basis: 'total' },
      within_budget: true,
    },
    sources: [
      {
        id: 's1',
        title: 'Japan Guide',
        url: 'https://example.com/japan',
        domain: 'example.com',
        category: 'guide',
        confidence: 0.9,
        verification: 'verified',
        retrieved_at: '2026-11-22T10:00:00Z',
        section: 'attractions',
      },
    ],
    synthesis_status: 'complete',
    research_notes: ['Verified against guide evidence.'],
    schema_version: '1.0',
    pricing_disclaimer: 'Estimates only.',
  };
}

describe('research mapping', () => {
  it('maps snake_case research content to the UI model', () => {
    const result = apiResearchToResult(content());

    expect(result).not.toBeNull();
    expect(result?.destination).toBe('Japan');
    expect(result?.attractions[0].estimatedDuration).toBe('2 hours');
    expect(result?.practicalInfo.bestTimeToVisit).toBe('Spring.');
    expect(result?.budget.totalEstimate).toBe(2000);
    expect(result?.budget.statedBudget?.currency).toBe('USD');
    expect(result?.sources[0].retrievedAt).toBe('2026-11-22T10:00:00Z');
  });

  it('returns null when no result has been persisted yet', () => {
    expect(apiResearchToResult(null)).toBeNull();
  });

  it('maps completed and failed jobs', () => {
    const completed: ApiResearchResponse = {
      job: {
        id: 'job-1',
        trip_id: 'trip-1',
        status: 'completed',
        created_at: '2026-11-22T10:00:00Z',
        updated_at: '2026-11-22T10:05:00Z',
      },
      result: content(),
    };

    const mapped = mapResearchResponse(completed);
    expect(mapped.job?.status).toBe('completed');
    expect(mapped.result?.destination).toBe('Japan');

    const failed = mapResearchResponse({
      job: { ...completed.job!, status: 'failed' },
      result: null,
    });
    expect(failed.job?.status).toBe('failed');
    expect(failed.result).toBeNull();
  });

  it('identifies active research states', () => {
    expect(isResearchActive('pending')).toBe(true);
    expect(isResearchActive('processing')).toBe(true);
    expect(isResearchActive('retry_scheduled')).toBe(true);
    expect(isResearchActive('rate_limited')).toBe(true);
    expect(isResearchActive('completed')).toBe(false);
    expect(isResearchActive('failed')).toBe(false);
    expect(isResearchActive(null)).toBe(false);
  });

  it('derives loading, completion and failure view states', () => {
    const job = {
      id: 'job-1',
      tripId: 'trip-1',
      createdAt: '2026-11-22T10:00:00Z',
      updatedAt: '2026-11-22T10:05:00Z',
    };

    expect(
      researchViewState({ job: { ...job, status: 'pending' }, result: null })
    ).toEqual({ active: true, failed: false, hasResult: false });

    expect(
      researchViewState({ job: { ...job, status: 'processing' }, result: null })
    ).toEqual({ active: true, failed: false, hasResult: false });

    expect(
      researchViewState({ job: { ...job, status: 'rate_limited' }, result: null })
    ).toEqual({ active: true, failed: false, hasResult: false });

    expect(
      researchViewState({
        job: { ...job, status: 'completed' },
        result: apiResearchToResult(content()),
      })
    ).toEqual({ active: false, failed: false, hasResult: true });

    expect(
      researchViewState({ job: { ...job, status: 'failed' }, result: null })
    ).toEqual({ active: false, failed: true, hasResult: false });
  });

  it('labels research progress without internal details', () => {
    expect(researchStatusLabel('processing')).toBe(
      'Researching your destination'
    );
    expect(researchStatusLabel('failed')).toBe('Research could not finish');
    expect(researchStatusLabel(null)).toBe('Research not started');
    expect(researchStatusLabel('processing')).not.toMatch(/groq|tavily|prompt/i);
  });

  it('flags results as outdated only when the trip changed afterwards', () => {
    const jobTime = '2026-11-22T10:00:00Z';

    expect(isResearchOutdated('2026-11-22T10:05:00Z', jobTime)).toBe(true);
    expect(isResearchOutdated('2026-11-22T09:55:00Z', jobTime)).toBe(false);
    expect(isResearchOutdated(jobTime, jobTime)).toBe(false);
    expect(isResearchOutdated(null, jobTime)).toBe(false);
    expect(isResearchOutdated('not-a-date', jobTime)).toBe(false);
  });

  it('formats money and source labels safely', () => {
    expect(formatResearchMoney(2000, 'USD')).toContain('2,000');
    expect(formatResearchMoney(1200, null)).toBe('1,200');
    expect(formatResearchMoney(null, 'USD')).toBeNull();
    expect(sourceCategoryLabel('official')).toBe('Official');
    expect(formatResearchDate('not-a-date')).toBe('');
  });

  it('maps research job with stages', () => {
    const apiJob = {
      id: 'job-1',
      trip_id: 'trip-1',
      status: 'processing' as const,
      stages: [
        {
          key: 'preferences',
          label: 'Understanding preferences',
          status: 'completed' as const,
          description: 'Confirmed',
        },
        {
          key: 'destination',
          label: 'Researching destination',
          status: 'running' as const,
          description: 'Overview',
        },
      ],
      created_at: '2026-11-22T10:00:00Z',
      updated_at: '2026-11-22T10:01:00Z',
    };
    const mapped = mapResearchJob(apiJob);
    expect(mapped.stages).toHaveLength(2);
    expect(mapped.stages?.[0].status).toBe('completed');
    expect(mapped.stages?.[1].status).toBe('running');
  });

  it('maps v2 structured hotels, restaurants, day trips, and Google Images links', () => {
    const raw = content();
    raw.restaurants = [
      {
        name: 'Orchard',
        cuisine: 'Tibetan & Asian',
        area: 'Rajpur Road',
        description: 'Popular hill-view dining spot.',
        source_ids: ['s1'],
        booking_links: [
          {
            label: 'Tripadvisor',
            url: 'https://www.tripadvisor.com/Search?q=Orchard',
            provider: 'Tripadvisor',
          },
        ],
      },
    ];
    raw.day_trips = [
      {
        name: 'Tiger Falls Excursion',
        region: 'Chakrata',
        description: 'Scenic waterfall excursion.',
        distance_note: '~90 km',
        source_ids: ['s1'],
      },
    ];
    raw.accommodation.hotels = [
      {
        name: 'Seyfert Sarovar Premiere',
        area: 'Rajpur Road',
        price_per_night: 4200,
        currency: 'INR',
        matches_budget: true,
        rating: 4.3,
        review_count: 450,
        source_ids: ['s1'],
      },
    ];
    raw.budget.completeness_status = 'complete';
    raw.budget.remaining_budget = 500;

    const result = apiResearchToResult(raw);
    expect(result?.restaurants?.[0].name).toBe('Orchard');
    expect(result?.dayTrips?.[0].region).toBe('Chakrata');
    expect(result?.accommodation.hotels?.[0].matchesBudget).toBe(true);
    expect(result?.budget.completenessStatus).toBe('complete');
    expect(result?.budget.remainingBudget).toBe(500);
    expect(googleImagesSearchUrl('Robbers Cave', 'Dehradun')).toBe(
      'https://www.google.com/search?tbm=isch&q=Robbers%20Cave%20Dehradun'
    );
  });

  it('maps Task 5.3B hotel ranking, flights/trains, transfers, and category statuses', () => {
    const raw = content();
    raw.accommodation.hotels = [
      {
        id: 'hotel-1',
        name: 'Rajpur Stay',
        area: 'Rajpur Road',
        price_per_night: 3500,
        currency: 'INR',
        price_status: 'verified_offer',
        recommendation_label: 'Best value',
        amenities: ['Wifi', 'Breakfast'],
        checkin_date: '2026-12-10',
        checkout_date: '2026-12-15',
        guests: 2,
        rooms: 1,
        is_selected: true,
        source_ids: ['s1'],
      },
    ];
    raw.transportation.routes = [
      {
        id: 'train-1',
        mode: 'Train',
        departure_location: 'Delhi',
        arrival_location: 'Dehradun',
        train_number: '12017',
        cabin_or_class: 'CC',
        price_status: 'sourced_indicative',
        source_ids: ['s1'],
      },
    ];
    raw.transportation.transfers = [
      {
        id: 'tx-1',
        transfer_category: 'airport_transfer',
        name: 'Jolly Grant Airport Cab',
        route: 'DED -> Central Dehradun',
        description: 'Prepaid taxi counter outside terminal.',
        price_status: 'unavailable',
        is_approximate: true,
        source_ids: ['s1'],
      },
    ];
    raw.category_statuses = [
      { category: 'accommodation', status: 'completed', option_count: 1 },
      { category: 'flights', status: 'partial', message: 'Search links only', option_count: 1 },
    ];
    raw.booking_selection_note = 'Accommodation uses your selected stay: Rajpur Stay.';

    const mapped = apiResearchToResult(raw);
    expect(mapped?.accommodation.hotels?.[0].recommendationLabel).toBe('Best value');
    expect(mapped?.accommodation.hotels?.[0].isSelected).toBe(true);
    expect(mapped?.accommodation.hotels?.[0].amenities).toEqual(['Wifi', 'Breakfast']);
    expect(mapped?.transportation.routes?.[0].trainNumber).toBe('12017');
    expect(mapped?.transportation.transfers?.[0].isApproximate).toBe(true);
    expect(mapped?.categoryStatuses).toHaveLength(2);
    expect(mapped?.bookingSelectionNote).toContain('Rajpur Stay');
    expect(priceStatusLabel('verified_offer')).toBe('Verified offer');
    expect(priceStatusLabel('unavailable')).toBe('Price unavailable');
  });

  it('maps Task 5.3C extended image metadata, attribution, license, and candidates', () => {
    const raw = content();
    raw.destination_image = {
      id: 'img-jp',
      entity_type: 'destination',
      entity_id: 'destination',
      image_url: 'https://upload.wikimedia.org/wikipedia/commons/a/a1/Japan.jpg',
      image_search_url: 'https://www.google.com/search?tbm=isch&q=Japan+travel',
      source_name: 'Wikimedia Commons',
      source_url: 'https://commons.wikimedia.org/wiki/File:Japan.jpg',
      source_domain: 'upload.wikimedia.org',
      alt_text: 'Japan panoramic view',
      attribution: 'Traveler (via Wikimedia Commons)',
      license: 'CC BY-SA 4.0',
      license_url: 'https://creativecommons.org/licenses/by-sa/4.0',
      reuse_status: 'licensed_reusable',
      width: 1200,
      height: 800,
      image_status: 'verified',
      is_primary: true,
      candidates: [
        {
          id: 'cand-1',
          image_url: 'https://upload.wikimedia.org/wikipedia/commons/a/a1/Japan.jpg',
          image_search_url: 'https://www.google.com/search?tbm=isch&q=Japan+travel',
          license: 'CC BY-SA 4.0',
          reuse_status: 'licensed_reusable',
          image_status: 'verified',
        },
      ],
    };

    const mapped = apiResearchToResult(raw);
    expect(mapped?.destinationImage?.imageUrl).toBe(
      'https://upload.wikimedia.org/wikipedia/commons/a/a1/Japan.jpg'
    );
    expect(mapped?.destinationImage?.license).toBe('CC BY-SA 4.0');
    expect(mapped?.destinationImage?.licenseUrl).toBe(
      'https://creativecommons.org/licenses/by-sa/4.0'
    );
    expect(mapped?.destinationImage?.reuseStatus).toBe('licensed_reusable');
    expect(mapped?.destinationImage?.altText).toBe('Japan panoramic view');
    expect(mapped?.destinationImage?.candidates).toHaveLength(1);
  });

  it('maps Task 5.4.1 pricing basis, calculation formula, and price source metadata', () => {
    const raw = content();
    raw.budget.breakdown = [
      {
        category: 'Accommodation',
        amount: 21000,
        currency: 'INR',
        scope: 'fixed_total',
        pricing_basis: 'per_room_per_night',
        unit_amount: 7000,
        nights: 3,
        rooms: 1,
        travellers: 1,
        price_source: 'research_estimate',
        calculation_label: '₹7,000 / room / night × 3 nights × 1 room',
        assumption_note: 'Assumed 1 room for 1 traveler',
        note: 'Estimated stay',
      },
    ];
    const mapped = apiResearchToResult(raw);
    const acc = mapped?.budget.breakdown[0];
    expect(acc?.amount).toBe(21000);
    expect(acc?.scope).toBe('fixed_total');
    expect(acc?.pricingBasis).toBe('per_room_per_night');
    expect(acc?.unitAmount).toBe(7000);
    expect(acc?.nights).toBe(3);
    expect(acc?.rooms).toBe(1);
    expect(acc?.calculationLabel).toBe('₹7,000 / room / night × 3 nights × 1 room');
    expect(acc?.priceSource).toBe('research_estimate');
    expect(formatPricingBasisLabel('per_room_per_night')).toBe('Per room / night');
    expect(formatPricingBasisLabel('fixed_total')).toBe('Fixed total');
    expect(formatPriceSourceLabel('user_entered')).toBe('User entered');
  });
});
