import type {
  ApiResearchContent,
  ApiResearchJob,
  ApiResearchResponse,
} from '../types/api';
import type {
  ResearchJob,
  ResearchJobStatus,
  ResearchResult,
  ResearchSourceCategory,
  ResearchState,
  ResearchVerification,
} from '../types';

const SOURCE_CATEGORY_LABELS: Record<ResearchSourceCategory, string> = {
  official: 'Official',
  tourism: 'Tourism',
  guide: 'Guide',
  transport: 'Transport',
  accommodation: 'Stay',
  food: 'Food',
  safety: 'Safety',
  other: 'Source',
};

const VERIFICATION_LABELS: Record<ResearchVerification, string> = {
  verified: 'Verified source',
  estimated: 'Estimated',
  unverified: 'Unverified',
};

export function mapResearchJob(job: ApiResearchJob): ResearchJob {
  return {
    id: job.id,
    tripId: job.trip_id,
    status: job.status,
    stages: job.stages?.map((s) => ({
      key: s.key,
      label: s.label,
      status: s.status,
      description: s.description,
    })),
    createdAt: job.created_at,
    updatedAt: job.updated_at,
  };
}

export function apiResearchToResult(
  content: ApiResearchContent | null
): ResearchResult | null {
  if (!content) {
    return null;
  }
  return {
    destination: content.destination,
    overview: content.overview,
    highlights: content.highlights,
    insights: (content.insights ?? []).map((insight) => ({
      title: insight.title,
      detail: insight.detail,
    })),
    attractions: (content.attractions ?? []).map((attraction) => ({
      name: attraction.name,
      category: attraction.category,
      description: attraction.description,
      location: attraction.location,
      estimatedDuration: attraction.estimated_duration,
      priceNote: attraction.price_note,
      bestTime: attraction.best_time,
      sourceIds: attraction.source_ids ?? [],
    })),
    localExperiences: (content.local_experiences ?? []).map((experience) => ({
      name: experience.name,
      category: experience.category,
      description: experience.description,
      priceNote: experience.price_note,
      bestFor: experience.best_for,
      sourceIds: experience.source_ids ?? [],
    })),
    transportation: {
      overview: content.transportation?.overview ?? '',
      options: (content.transportation?.options ?? []).map((option) => ({
        mode: option.mode,
        description: option.description,
        costEstimate: option.cost_estimate,
        tips: option.tips,
        sourceIds: option.source_ids ?? [],
      })),
    },
    accommodation: {
      overview: content.accommodation?.overview ?? '',
      areas: (content.accommodation?.areas ?? []).map((area) => ({
        name: area.name,
        description: area.description,
        priceRange: area.price_range,
        bestFor: area.best_for,
        sourceIds: area.source_ids ?? [],
      })),
    },
    practicalInfo: {
      visa: content.practical_info?.visa ?? null,
      safety: content.practical_info?.safety ?? null,
      health: content.practical_info?.health ?? null,
      money: content.practical_info?.money ?? null,
      connectivity: content.practical_info?.connectivity ?? null,
      localCustoms: content.practical_info?.local_customs ?? null,
      bestTimeToVisit: content.practical_info?.best_time_to_visit ?? null,
      packing: content.practical_info?.packing ?? null,
      sourceIds: content.practical_info?.source_ids ?? [],
    },
    budget: {
      currency: content.budget?.currency ?? null,
      totalEstimate: content.budget?.total_estimate ?? null,
      perPersonEstimate: content.budget?.per_person_estimate ?? null,
      breakdown: (content.budget?.breakdown ?? []).map((item) => ({
        category: item.category,
        amount: item.amount,
        note: item.note,
      })),
      notes: content.budget?.notes ?? [],
      statedBudget: content.budget?.stated_budget
        ? {
            amount: content.budget.stated_budget.amount,
            currency: content.budget.stated_budget.currency,
            basis: content.budget.stated_budget.basis,
          }
        : null,
      withinBudget: content.budget?.within_budget ?? null,
    },
    sources: (content.sources ?? []).map((source) => ({
      id: source.id,
      title: source.title,
      url: source.url,
      domain: source.domain,
      category: source.category,
      confidence: source.confidence ?? 0.8,
      verification: source.verification ?? 'unverified',
      retrievedAt: source.retrieved_at,
      section: source.section,
    })),
    synthesisStatus: content.synthesis_status ?? 'complete',
    researchNotes: content.research_notes ?? [],
    schemaVersion: content.schema_version ?? '1.0',
    pricingDisclaimer: content.pricing_disclaimer ?? '',
  };
}

export function mapResearchResponse(response: ApiResearchResponse): ResearchState {
  return {
    job: response.job ? mapResearchJob(response.job) : null,
    result: apiResearchToResult(response.result),
  };
}

export function isResearchActive(
  status: ResearchJobStatus | null | undefined
): boolean {
  return (
    status === 'pending' ||
    status === 'processing' ||
    status === 'retry_scheduled' ||
    status === 'rate_limited'
  );
}

export interface ResearchViewState {
  active: boolean;
  failed: boolean;
  hasResult: boolean;
}

export function researchViewState(research: ResearchState): ResearchViewState {
  return {
    active: isResearchActive(research.job?.status),
    failed: research.job?.status === 'failed' && !research.result,
    hasResult: research.result !== null,
  };
}

const RESEARCH_STATUS_LABELS: Record<ResearchJobStatus, string> = {
  pending: 'Preparing your research',
  processing: 'Researching your destination',
  retry_scheduled: 'Waiting to continue research',
  rate_limited: 'Research paused briefly by the provider',
  completed: 'Research complete',
  failed: 'Research could not finish',
};

export function researchStatusLabel(
  status: ResearchJobStatus | null | undefined
): string {
  return status ? RESEARCH_STATUS_LABELS[status] : 'Research not started';
}

export function isResearchOutdated(
  tripUpdatedAt: string | null,
  jobCreatedAt: string | null
): boolean {
  if (!tripUpdatedAt || !jobCreatedAt) {
    return false;
  }
  const tripTime = Date.parse(tripUpdatedAt);
  const jobTime = Date.parse(jobCreatedAt);
  if (Number.isNaN(tripTime) || Number.isNaN(jobTime)) {
    return false;
  }
  return tripTime > jobTime;
}

export function formatResearchMoney(
  amount: number | null,
  currency: string | null
): string | null {
  if (amount === null) {
    return null;
  }
  if (!currency || !/^[A-Z]{3}$/.test(currency)) {
    return `${Math.round(amount).toLocaleString()}`;
  }
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${Math.round(amount).toLocaleString()} ${currency}`;
  }
}

export function formatResearchDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  return date.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function sourceCategoryLabel(category: ResearchSourceCategory): string {
  return SOURCE_CATEGORY_LABELS[category] ?? 'Source';
}

export function researchVerificationLabel(
  verification: ResearchVerification
): string {
  return VERIFICATION_LABELS[verification] ?? 'Unverified';
}

export function isResearchIncomplete(result: ResearchResult | null): boolean {
  return result?.synthesisStatus === 'incomplete';
}
