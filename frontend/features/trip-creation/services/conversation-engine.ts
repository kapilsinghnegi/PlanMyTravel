import {
  CORE_FIELDS,
  emptyProfile,
  fieldLabel,
  now,
} from '../types';
import type {
  BudgetValue,
  ChatMessage,
  ExtractionResult,
  ExtractionUpdate,
  ResearchResult,
  TripProfile,
  TripProfileFieldName,
  TripQuestion,
  TripWorkspaceState,
} from '../types';

const MONTH_LABELS: Record<string, string> = {
  jan: 'January',
  feb: 'February',
  mar: 'March',
  apr: 'April',
  may: 'May',
  jun: 'June',
  jul: 'July',
  aug: 'August',
  sep: 'September',
  oct: 'October',
  nov: 'November',
  dec: 'December',
};

const MONTH_PATTERN =
  'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?';

const INTEREST_KEYWORDS: [string, string][] = [
  ['scenery', 'Scenery'],
  ['scenic', 'Scenery'],
  ['beach', 'Beaches'],
  ['beaches', 'Beaches'],
  ['coast', 'Coast'],
  ['mountain', 'Mountains'],
  ['mountains', 'Mountains'],
  ['hiking', 'Hiking'],
  ['nature', 'Nature'],
  ['wildlife', 'Wildlife'],
  ['food', 'Local food'],
  ['cuisine', 'Local food'],
  ['culinary', 'Local food'],
  ['street food', 'Local food'],
  ['culture', 'Culture'],
  ['cultural', 'Culture'],
  ['history', 'History'],
  ['historical', 'History'],
  ['museum', 'Museums'],
  ['museums', 'Museums'],
  ['temple', 'Temples'],
  ['temples', 'Temples'],
  ['shrine', 'Temples'],
  ['shrines', 'Temples'],
  ['adventure', 'Adventure'],
  ['architecture', 'Architecture'],
  ['nightlife', 'Nightlife'],
  ['shopping', 'Shopping'],
  ['relaxation', 'Relaxation'],
  ['art', 'Art'],
  ['music', 'Music'],
  ['photography', 'Photography'],
];

const INTEREST_LABELS = new Set(INTEREST_KEYWORDS.map(([, label]) => label.toLowerCase()));

const TRAVEL_STYLE_KEYWORDS: [string, string][] = [
  ['relaxed', 'Relaxed'],
  ['chill', 'Relaxed'],
  ['leisurely', 'Relaxed'],
  ['balanced', 'Balanced'],
  ['moderate', 'Balanced'],
  ['packed', 'Packed'],
  ['busy', 'Packed'],
  ['full', 'Packed'],
  ['adventure', 'Adventure-focused'],
  ['adventurous', 'Adventure-focused'],
  ['active', 'Adventure-focused'],
];

const ACCOMMODATION_KEYWORDS: [string, string][] = [
  ['hotel', 'Hotel'],
  ['hostel', 'Hostel'],
  ['resort', 'Resort'],
  ['airbnb', 'Airbnb'],
  ['apartment', 'Apartment'],
  ['boutique', 'Boutique hotel'],
  ['luxury', 'Luxury hotel'],
  ['lodge', 'Lodge'],
  ['villa', 'Villa'],
  ['homestay', 'Homestay'],
  ['guesthouse', 'Guesthouse'],
  ['ryokan', 'Ryokan'],
];

const CURRENCY_SYMBOLS: [string, string][] = [
  ['₹', 'INR'],
  ['$', 'USD'],
  ['€', 'EUR'],
  ['£', 'GBP'],
  ['¥', 'JPY'],
];

const CURRENCY_NAMES: [RegExp, string][] = [
  [/\b(?:inr|rupees?|rs)\b/i, 'INR'],
  [/\b(?:usd|dollars?)\b/i, 'USD'],
  [/\b(?:eur|euros?)\b/i, 'EUR'],
  [/\b(?:gbp|pounds?|sterling)\b/i, 'GBP'],
  [/\b(?:jpy|yen)\b/i, 'JPY'],
];

const MAGNITUDES: [RegExp, number][] = [
  [/\b(?:k|thousand)\b/i, 1_000],
  [/\b(?:lakh|lakhs|lac|lacs)\b/i, 100_000],
  [/\b(?:crore|crores|cr)\b/i, 10_000_000],
  [/\b(?:million|mn)\b/i, 1_000_000],
  [/\b(?:billion|bn)\b/i, 1_000_000_000],
];

/**
 * Words that end a place name or should never be treated as one. This keeps
 * "Japan from India" from being read as a single destination.
 */
const PLACE_STOP_WORDS = new Set([
  'from',
  'to',
  'for',
  'in',
  'on',
  'at',
  'with',
  'without',
  'under',
  'over',
  'below',
  'above',
  'within',
  'around',
  'about',
  'approximately',
  'approx',
  'during',
  'next',
  'this',
  'last',
  'by',
  'via',
  'and',
  'or',
  'but',
  'per',
  'each',
  'including',
  'excluding',
  'starting',
  'leaving',
  'departing',
  'budget',
  'trip',
  'holiday',
  'vacation',
  'tour',
  'days',
  'day',
  'nights',
  'night',
  'weeks',
  'week',
  'months',
  'month',
  'year',
  'years',
  'people',
  'person',
  'persons',
  'traveller',
  'travellers',
  'traveler',
  'travelers',
  'adult',
  'adults',
  'solo',
  'couple',
  'family',
  'group',
  'a',
  'an',
  'the',
  'some',
  'any',
  'my',
  'our',
  'i',
  'we',
  'me',
  'us',
  'travel',
  'traveling',
  'travelling',
  'plan',
  'planning',
  'go',
  'going',
  'visit',
  'visiting',
  'explore',
  'exploring',
  'see',
  'know',
  'book',
  'find',
  'start',
  'make',
  'take',
  'have',
  'be',
  'do',
  'get',
  'spend',
  'stay',
  'eat',
  'try',
  'learn',
  'experience',
  'enjoy',
  'relax',
  'discover',
  'suggest',
  'recommend',
  'help',
  'create',
  'build',
  'customize',
  'change',
  'adjust',
  'update',
  'yes',
  'no',
  'okay',
  'ok',
  'sure',
  'please',
  'thanks',
  'thank',
  'you',
  'what',
  'where',
  'when',
  'how',
  'which',
  'who',
  'something',
  'somewhere',
  'anywhere',
]);

const DEPARTURE_CLAUSE =
  /\b(?:from|departing from|leaving from|starting from|flying from)\s+[^,.;!?]*?(?=\s+(?:to|for|under|within|with|in|on|at|and|but|budget|around|about|during|next|this|by|via)\b|[,.;!?]|$)/i;

const DISCOVERY_TERMS = [
  'suggest',
  'recommend',
  'where should',
  'where can',
  'any ideas',
  'surprise me',
  'you choose',
  'pick a',
  'choose a',
];

function includesWord(text: string, word: string): boolean {
  return new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').test(
    text
  );
}

function normalizePlace(raw: string): string | null {
  const words = raw
    .replace(/[.,;:!?]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  const kept: string[] = [];
  for (const word of words) {
    const clean = word.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '');
    if (!clean) {
      continue;
    }
    if (PLACE_STOP_WORDS.has(clean.toLowerCase())) {
      break;
    }
    kept.push(clean);
    if (kept.length === 4) {
      break;
    }
  }

  const value = kept.join(' ').trim();
  if (!value) {
    return null;
  }
  if (/\d/.test(value)) {
    return null;
  }

  const lower = value.toLowerCase();
  if (INTEREST_LABELS.has(lower)) {
    return null;
  }
  if (/^(january|february|march|april|may|june|july|august|september|october|november|december)$/.test(lower)) {
    return null;
  }

  return value
    .split(' ')
    .map((word) =>
      word.length <= 3 && word === word.toUpperCase()
        ? word
        : word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()
    )
    .join(' ');
}

function stripDepartureClause(text: string): string {
  return text.replace(DEPARTURE_CLAUSE, ' ').replace(/\s+/g, ' ').trim();
}

function extractDestination(
  text: string,
  expectedField?: TripProfileFieldName
): string | null {
  const withoutDeparture = stripDepartureClause(text);

  const patterns = [
    /\b(?:destination(?:\s+is|:)?|going to|heading to|travel(?:l)?ing to|trip to|visit|visiting|explore|exploring)\s+([^,.;!?]+)/i,
    /\b(?:make it|change it to|switch it to|change to|switch to|move it to)\s+([^,.;!?]+)/i,
    /\bto\s+(?!(?:go|see|visit|explore|travel|stay|relax|eat|try|have|be|do|spend|book|find|make|take|get|know|learn|enjoy|discover|suggest|recommend|help|create|build|customize|change|adjust|update)\b)([^,.;!?]+)/i,
    /\b([A-Z][a-zA-Z'’.-]*(?:\s+[A-Z][a-zA-Z'’.-]*){0,3})\s+trip\b/,
  ];

  for (const pattern of patterns) {
    // Every match is tried because a phrase like "I want to go to Japan"
    // contains a filler "to" before the real destination.
    const regex = new RegExp(pattern.source, `${pattern.flags}g`);
    for (const match of withoutDeparture.matchAll(regex)) {
      if (match[1]) {
        const place = normalizePlace(match[1]);
        if (place) {
          return place;
        }
      }
    }
  }

  if (expectedField !== 'destination') {
    return null;
  }

  const lower = withoutDeparture.toLowerCase();
  if (
    DISCOVERY_TERMS.some((term) => lower.includes(term)) ||
    /^(?:no|nope|not sure|maybe|anywhere|surprise me|you (?:choose|decide)|suggest)/i.test(
      withoutDeparture
    )
  ) {
    return null;
  }

  if (
    withoutDeparture.split(/\s+/).length <= 4 &&
    !/\d/.test(withoutDeparture) &&
    !/\b(?:day|days|week|weeks|month|months|person|people|budget|trip)\b/i.test(
      withoutDeparture
    )
  ) {
    return normalizePlace(withoutDeparture);
  }

  return null;
}

function extractDuration(text: string): string | null {
  const dayMatch = text.match(/(\d+)\s*[-–]?\s*(day|night)s?\b/i);
  if (dayMatch) {
    const n = parseInt(dayMatch[1], 10);
    return `${n} day${n === 1 ? '' : 's'}`;
  }

  const weekMatch = text.match(/(\d+)\s*[-–]?\s*week\b/i);
  if (weekMatch) {
    const n = parseInt(weekMatch[1], 10);
    return `${n} week${n === 1 ? '' : 's'}`;
  }

  if (/\b(?:a|one)\s+week\b/i.test(text)) {
    return '1 week';
  }
  if (/\bfortnight\b/i.test(text)) {
    return '2 weeks';
  }
  if (/\bweekend\b/i.test(text)) {
    return 'Weekend';
  }

  return null;
}

function monthLabel(token: string): string {
  return MONTH_LABELS[token.toLowerCase().slice(0, 3)] ?? token;
}

function isModalMay(text: string, index: number): boolean {
  const after = text.slice(index, index + 24);
  return /^may\s+(?:i|we|you|he|she|it|they|be|have|need|want|go|take|try|not)\b/i.test(
    after
  );
}

function extractTravelDates(text: string): string | null {
  const lower = text.toLowerCase();

  if (/\bnext month\b/.test(lower)) {
    return 'Next month';
  }
  if (/\bnext year\b/.test(lower)) {
    return 'Next year';
  }
  if (/\bnext week\b/.test(lower)) {
    return 'Next week';
  }

  const seasonMatch = lower.match(/\b(this|next)\s+(spring|summer|autumn|fall|winter)\b/);
  if (seasonMatch) {
    const season = seasonMatch[2] === 'fall' ? 'autumn' : seasonMatch[2];
    return `${seasonMatch[1] === 'next' ? 'Next' : 'This'} ${season}`;
  }

  if (/\b(?:flexible|any ?time|not sure yet|not decided|unsure)\b/.test(lower)) {
    return 'Flexible';
  }

  const relativeMatch = lower.match(/\bin\s+(\d+)\s+(weeks?|months?)\b/);
  if (relativeMatch) {
    return `In ${relativeMatch[1]} ${relativeMatch[2]}`;
  }

  const dayMonth = text.match(
    new RegExp(`\\b(\\d{1,2})(?:st|nd|rd|th)?\\s+(${MONTH_PATTERN})\\b(?:\\s+(\\d{4}))?`, 'i')
  );
  if (dayMonth) {
    const year = dayMonth[3] ? ` ${dayMonth[3]}` : '';
    return `${dayMonth[1]} ${monthLabel(dayMonth[2])}${year}`;
  }

  const monthPattern = new RegExp(
    `\\b(early|mid|late)?[\\s-]*(${MONTH_PATTERN})\\b(?:\\s+(\\d{4}))?`,
    'gi'
  );
  for (const monthMatch of text.matchAll(monthPattern)) {
    // The match may include leading whitespace (or a qualifier), so check the
    // modal "may" from the month token itself rather than the match start.
    const monthStart =
      (monthMatch.index ?? 0) + monthMatch[0].indexOf(monthMatch[2]);
    if (
      monthMatch[2].toLowerCase().startsWith('may') &&
      isModalMay(text, monthStart)
    ) {
      continue;
    }
    const qualifier = monthMatch[1]
      ? `${monthMatch[1].charAt(0).toUpperCase()}${monthMatch[1].slice(1).toLowerCase()} `
      : '';
    const year = monthMatch[3] ? ` ${monthMatch[3]}` : '';
    return `${qualifier}${monthLabel(monthMatch[2])}${year}`;
  }

  return null;
}

function extractTravellers(text: string): number | null {
  const lower = text.toLowerCase();

  if (/\b(?:solo|alone|just me|by myself|on my own)\b/.test(lower)) {
    return 1;
  }
  if (/\b(?:couple|my partner|two of us|both of us)\b/.test(lower)) {
    return 2;
  }

  const familyMatch = lower.match(/\b(?:family|group)\s+of\s+(\d+)\b/);
  if (familyMatch) {
    return parseInt(familyMatch[1], 10);
  }

  const match = lower.match(
    /\b(\d+)\s*(?:people|persons?|travellers?|travelers?|adults?)\b/
  );
  if (match) {
    return parseInt(match[1], 10);
  }

  return null;
}

function detectCurrency(text: string): string | null {
  for (const [symbol, code] of CURRENCY_SYMBOLS) {
    if (text.includes(symbol)) {
      return code;
    }
  }
  for (const [pattern, code] of CURRENCY_NAMES) {
    if (pattern.test(text)) {
      return code;
    }
  }
  return null;
}

interface BudgetCandidate {
  amount: number;
  currency: string | null;
  score: number;
}

function extractBudget(
  text: string,
  existing?: BudgetValue | null
): BudgetValue | null {
  const lower = text.toLowerCase();
  const budgetContext =
    /\b(?:budget|spend|spending|cost|costs|price|prices|afford|under|within|around|about|approximately|approx|max|maximum|up ?to|total|per person|each)\b/.test(
      lower
    ) ||
    /[₹$€£¥]/.test(text) ||
    /\b(?:inr|usd|eur|gbp|jpy|rupees?|dollars?|euros?|pounds?|yen|lakh|lakhs|lac|lacs|crore|crores|thousand|million|billion)\b/.test(
      lower
    );

  if (!budgetContext) {
    return null;
  }

  const amountPattern =
    /(?:(₹|rs\.?|inr|\$|usd|€|eur|£|gbp|¥|jpy)\s*)?(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr|k|thousand|million|mn|billion|bn)?/gi;

  const candidates: BudgetCandidate[] = [];
  let match: RegExpExecArray | null;

  while ((match = amountPattern.exec(text)) !== null) {
    const [full, currencyToken, rawNumber, magnitudeToken] = match;
    const index = match.index;
    const after = text.slice(index + full.length);

    if (
      /^\s*[-–]?\s*(?:day|days|night|nights|week|weeks|month|months|person|people|traveller|travellers|traveler|travelers|adult|adults|star|stars|hour|hours|minute|minutes|am|pm|%)\b/i.test(
        after
      ) ||
      /^\s*:/.test(after)
    ) {
      continue;
    }

    const numeric = parseFloat(rawNumber.replace(/,/g, ''));
    if (!Number.isFinite(numeric)) {
      continue;
    }

    let multiplier = 1;
    if (magnitudeToken) {
      const magnitude = MAGNITUDES.find(([pattern]) => pattern.test(magnitudeToken));
      if (magnitude) {
        multiplier = magnitude[1];
      }
    }

    if (!magnitudeToken && numeric >= 1900 && numeric <= 2100) {
      continue;
    }

    const windowStart = Math.max(0, index - 24);
    const windowText = lower.slice(windowStart, index + full.length + 24);
    let score = 0;

    if (currencyToken) {
      score += 3;
    }
    if (magnitudeToken) {
      score += 3;
    }
    if (
      /\b(?:budget|spend|cost|under|within|around|about|max|maximum|up ?to|total|afford|per person|each)\b/.test(
        windowText
      )
    ) {
      score += 1;
    }

    const currency =
      (currencyToken
        ? detectCurrency(currencyToken)
        : null) ??
      detectCurrency(text) ??
      (magnitudeToken && /\b(?:lakh|lakhs|lac|lacs|crore|crores|cr)\b/i.test(magnitudeToken)
        ? 'INR'
        : null);

    if (!currency && !existing?.currency) {
      continue;
    }

    candidates.push({
      amount: Math.round(numeric * multiplier),
      currency: currency ?? existing?.currency ?? null,
      score,
    });
  }

  const best = candidates.sort((a, b) => b.score - a.score)[0];
  if (!best || best.score <= 0) {
    return null;
  }

  const scope = /\b(?:per person|per head|each|pp)\b/.test(lower)
    ? ('per person' as const)
    : ('total' as const);

  return {
    amount: best.amount,
    currency: best.currency ?? 'INR',
    scope,
  };
}

function extractInterests(text: string): string[] {
  const interests: string[] = [];
  for (const [keyword, label] of INTEREST_KEYWORDS) {
    if (includesWord(text, keyword) && !interests.includes(label)) {
      interests.push(label);
    }
  }
  return interests;
}

function extractTravelStyle(text: string): string | null {
  for (const [keyword, label] of TRAVEL_STYLE_KEYWORDS) {
    if (includesWord(text, keyword)) {
      return label;
    }
  }
  return null;
}

function extractAccommodation(text: string): string | null {
  for (const [keyword, label] of ACCOMMODATION_KEYWORDS) {
    if (includesWord(text, keyword)) {
      return label;
    }
  }
  return null;
}

function extractDeparture(text: string): string | null {
  const match = text.match(
    /\b(?:from|departing from|leaving from|starting from|flying from)\s+([^,.;!?]+)/i
  );
  if (!match) {
    return null;
  }
  return normalizePlace(match[1]);
}

function extractSpecialRequirements(text: string): string[] {
  const requirements: string[] = [];
  const reqKeywords: [string, string][] = [
    ['accessible', 'Accessible'],
    ['wheelchair', 'Wheelchair accessible'],
    ['dietary', 'Dietary requirements'],
    ['vegetarian', 'Vegetarian'],
    ['vegan', 'Vegan'],
    ['pet', 'Pet-friendly'],
    ['pets', 'Pet-friendly'],
    ['allergy', 'Allergy-friendly'],
    ['allergies', 'Allergy-friendly'],
    ['mobility', 'Mobility assistance'],
  ];
  for (const [keyword, label] of reqKeywords) {
    if (includesWord(text, keyword) && !requirements.includes(label)) {
      requirements.push(label);
    }
  }
  return requirements;
}

export function extractFromMessage(
  message: string,
  profile: TripProfile,
  expectedField?: TripProfileFieldName
): ExtractionResult {
  const text = message.trim();
  const updates: ExtractionResult['updates'] = {};

  const departure = extractDeparture(text);
  if (departure) {
    updates.departureLocation = {
      value: departure,
      status: 'known',
      source: 'user',
    };
  }

  const destination = extractDestination(text, expectedField);
  if (destination && destination.toLowerCase() !== departure?.toLowerCase()) {
    updates.destination = {
      value: destination,
      status: 'known',
      source: 'user',
    };
  }

  const duration = extractDuration(text);
  if (duration) {
    updates.duration = { value: duration, status: 'known', source: 'user' };
  }

  const travelDates = extractTravelDates(text);
  if (travelDates) {
    updates.travelDates = {
      value: travelDates,
      status: 'known',
      source: 'user',
    };
  }

  const travellers = extractTravellers(text);
  if (travellers != null) {
    updates.travellers = { value: travellers, status: 'known', source: 'user' };
  }

  const budget = extractBudget(text, profile.budget.value);
  if (budget) {
    updates.budget = { value: budget, status: 'known', source: 'user' };
  }

  const interests = extractInterests(text);
  if (interests.length > 0) {
    const existing = profile.interests.value ?? [];
    updates.interests = {
      value: [...new Set([...existing, ...interests])],
      status: 'known',
      source: 'user',
    };
  }

  const travelStyle = extractTravelStyle(text);
  if (travelStyle) {
    updates.travelStyle = {
      value: travelStyle,
      status: 'known',
      source: 'user',
    };
  }

  const accommodation = extractAccommodation(text);
  if (accommodation) {
    updates.accommodationPreference = {
      value: accommodation,
      status: 'known',
      source: 'user',
    };
  }

  const specialRequirements = extractSpecialRequirements(text);
  if (specialRequirements.length > 0) {
    const existing = profile.specialRequirements.value ?? [];
    updates.specialRequirements = {
      value: [...new Set([...existing, ...specialRequirements])],
      status: 'known',
      source: 'user',
    };
  }

  return { updates };
}

function setField(
  profile: TripProfile,
  name: TripProfileFieldName,
  update: ExtractionUpdate
): TripProfile {
  return {
    ...profile,
    [name]: {
      value: update.value,
      status: update.status,
      source: update.source,
      updatedAt: now(),
    },
  } as TripProfile;
}

export function applyUpdates(
  profile: TripProfile,
  result: ExtractionResult
): TripProfile {
  let next = profile;
  for (const [name, update] of Object.entries(result.updates)) {
    next = setField(next, name as TripProfileFieldName, update);
  }
  return next;
}

export function isCoreComplete(profile: TripProfile): boolean {
  return (
    CORE_FIELDS.every(
      (name) => profile[name].status === 'known' && profile[name].value != null
    ) &&
    profile.travellers.value != null &&
    profile.travellers.value > 0
  );
}

export function missingCoreFields(profile: TripProfile): TripProfileFieldName[] {
  return CORE_FIELDS.filter(
    (name) => profile[name].status !== 'known' || profile[name].value == null
  );
}

const QUICK_REPLIES: Partial<Record<TripProfileFieldName, string[]>> = {
  travelDates: ['Flexible', 'Next month', 'This summer', 'Next winter'],
  travellers: ['Solo', 'Couple', 'Family', 'Group of friends'],
  duration: ['3 days', '5 days', '7 days', '10 days'],
};

const QUESTION_TEMPLATES: Partial<
  Record<
    TripProfileFieldName,
    { question: string; type: 'text' | 'choice' | 'number' }
  >
> = {
  destination: {
    question: 'Where would you like to go?',
    type: 'text',
  },
  duration: {
    question: 'How many days would you like to travel for?',
    type: 'number',
  },
  travelDates: {
    question: 'When are you thinking of traveling?',
    type: 'text',
  },
  travellers: {
    question: 'Who will be traveling with you?',
    type: 'choice',
  },
};

export function selectNextQuestion(
  profile: TripProfile,
  skippedFields: Set<TripProfileFieldName>
): TripQuestion | null {
  for (const name of CORE_FIELDS) {
    if (skippedFields.has(name)) {
      continue;
    }
    const field = profile[name];
    if (field.status === 'known' && field.value != null) {
      continue;
    }
    const template = QUESTION_TEMPLATES[name];
    if (!template) {
      continue;
    }
    return {
      field: name,
      label: fieldLabel(name),
      question: template.question,
      quickReplies: QUICK_REPLIES[name] ?? [],
      type: template.type,
    };
  }
  return null;
}

export function formatBudget(budget: BudgetValue): string {
  const locale = budget.currency === 'INR' ? 'en-IN' : 'en-US';
  try {
    const formatted = new Intl.NumberFormat(locale, {
      style: 'currency',
      currency: budget.currency,
      maximumFractionDigits: 0,
    }).format(budget.amount);
    return `${formatted} (${budget.scope})`;
  } catch {
    return `${budget.currency} ${budget.amount.toLocaleString()} (${budget.scope})`;
  }
}

export function parseBudgetValue(
  input: string,
  existing?: BudgetValue | null
): BudgetValue | null {
  return extractBudget(input, existing);
}

function describeUpdates(updates: ExtractionResult['updates']): string[] {
  const notes: string[] = [];

  if (updates.destination) {
    notes.push(`destination: ${String(updates.destination.value)}`);
  }
  if (updates.departureLocation) {
    notes.push(`departing from ${String(updates.departureLocation.value)}`);
  }
  if (updates.duration) {
    notes.push(`duration: ${String(updates.duration.value)}`);
  }
  if (updates.travelDates) {
    notes.push(`travel dates: ${String(updates.travelDates.value)}`);
  }
  if (updates.travellers) {
    const count = Number(updates.travellers.value);
    notes.push(`${count} traveller${count === 1 ? '' : 's'}`);
  }
  if (updates.budget) {
    notes.push(`budget: ${formatBudget(updates.budget.value as BudgetValue)}`);
  }
  if (updates.interests) {
    notes.push(`interests: ${(updates.interests.value as string[]).join(', ')}`);
  }
  if (updates.travelStyle) {
    notes.push(`travel style: ${String(updates.travelStyle.value)}`);
  }
  if (updates.accommodationPreference) {
    notes.push(`accommodation: ${String(updates.accommodationPreference.value)}`);
  }
  if (updates.specialRequirements) {
    notes.push(
      `special requirements: ${(updates.specialRequirements.value as string[]).join(', ')}`
    );
  }

  return notes;
}

function tripSummaryLines(profile: TripProfile): string[] {
  const lines: string[] = [];
  const budget = profile.budget.value;
  const interests = profile.interests.value ?? [];
  const specialRequirements = profile.specialRequirements.value ?? [];

  if (profile.destination.value) {
    lines.push(`Destination: ${profile.destination.value}`);
  }
  if (profile.duration.value) {
    lines.push(`Duration: ${profile.duration.value}`);
  }
  if (profile.travelDates.value) {
    lines.push(`Travel dates: ${profile.travelDates.value}`);
  }
  if (profile.departureLocation.value) {
    lines.push(`Departing from: ${profile.departureLocation.value}`);
  }
  if (profile.travellers.value != null && profile.travellers.value > 0) {
    lines.push(
      `Travellers: ${profile.travellers.value} traveller${profile.travellers.value === 1 ? '' : 's'}`
    );
  }
  if (budget) {
    lines.push(`Budget: ${formatBudget(budget)}`);
  }
  if (interests.length > 0) {
    lines.push(`Interests: ${interests.join(', ')}`);
  }
  if (profile.travelStyle.value) {
    lines.push(`Travel style: ${profile.travelStyle.value}`);
  }
  if (profile.accommodationPreference.value) {
    lines.push(`Accommodation: ${profile.accommodationPreference.value}`);
  }
  if (specialRequirements.length > 0) {
    lines.push(`Special requirements: ${specialRequirements.join(', ')}`);
  }

  return lines;
}

export function buildTripSummary(profile: TripProfile): string {
  const lines = tripSummaryLines(profile);
  if (lines.length === 0) {
    return "I don't have any trip details yet.";
  }
  return lines.map((line) => `• ${line}`).join('\n');
}

export function buildCollectionReply(
  profile: TripProfile,
  updates: ExtractionResult['updates'],
  question: TripQuestion | null,
  isFirst: boolean
): string {
  const notes = describeUpdates(updates);
  const parts: string[] = [];

  if (isFirst) {
    parts.push("That sounds like a great trip — I'd be glad to help you plan it.");
  }

  if (notes.length > 0) {
    parts.push(
      `${isFirst ? 'I have ' : 'Got it — '}${notes.join(', ')}.`
    );
  } else if (!isFirst) {
    parts.push('Thanks for the detail.');
  }

  if (question) {
    parts.push(question.question);
  }

  return parts.join(' ').trim();
}

export function buildReviewMessage(
  profile: TripProfile,
  updates?: ExtractionResult['updates']
): string {
  const notes = updates ? describeUpdates(updates) : [];
  const heading =
    notes.length > 0
      ? `Thanks — I've updated ${notes.join(', ')}. Here's the revised plan:`
      : "Here's what I have for your trip:";

  return [
    heading,
    '',
    buildTripSummary(profile),
    '',
    'Does this look right? Reply "yes" to start researching, or tell me what you\'d like to change.',
  ].join('\n');
}

export function buildChangesPrompt(): string {
  return 'Of course — what would you like to change? You can also edit any detail in the Trip Details panel.';
}

export function buildClarificationMessage(): string {
  return 'I want to make sure I get this right — would you like to confirm these details, or change something?';
}

export function buildResearchStartedMessage(scope: 'full' | 'partial'): string {
  if (scope === 'partial') {
    return "Thanks — I'll update the parts of your research affected by those changes. Everything else will stay as it is.";
  }
  return "Great — I'll research destinations, attractions, transportation, accommodation and costs for your trip now.";
}

export function buildResearchRunningNotice(): string {
  return "I'm still finishing the research. I'll apply your request as soon as it's done.";
}

export function buildResultsIntroMessage(
  profile: TripProfile,
  scope: 'full' | 'partial'
): string {
  const destination = profile.destination.value
    ? ` for ${profile.destination.value}`
    : '';
  const opening =
    scope === 'partial'
      ? `I've updated the research${destination}. Here's the revised picture:`
      : `Your research${destination} is ready. Here's what I found:`;
  return `${opening}\n\nWould you like to customize any of these recommendations? You can ask me here or edit the details in the Trip Details panel.`;
}

export function buildNoChangesMessage(): string {
  return "No problem — I'll keep the current recommendations. You can ask for changes any time.";
}

export function buildResearchErrorMessage(): string {
  return "I couldn't finish the research just now. Your trip details are safe — please try again in a moment.";
}

export type UserIntent = 'confirm' | 'reject' | 'change' | 'none';

const CONFIRM_PATTERNS: RegExp[] = [
  /\byes\b/,
  /\byeah\b/,
  /\byep\b/,
  /\byup\b/,
  /\bsure\b/,
  /\bok(?:ay)?\b/,
  /\bconfirm(?:ed)?\b/,
  /\blooks good\b/,
  /\bsounds good\b/,
  /\ball good\b/,
  /\bperfect\b/,
  /\bgreat\b/,
  /\bgo ahead\b/,
  /\bproceed\b/,
  /\bstart\b/,
  /\bthat works\b/,
  /\bdo it\b/,
  /\blet'?s go\b/,
  /\bcorrect\b/,
  /\bright\b/,
];

const REJECT_PATTERNS: RegExp[] = [
  /^(?:no|nope|nah)\b/,
  /\bnot (?:now|yet|really)\b/,
  /\bno thanks?\b/,
  /\bdon'?t\b/,
  /\bdo not\b/,
  /\bcancel\b/,
  /\bhold on\b/,
  /\bwait\b/,
  /\bnot (?:quite|right)\b/,
  /\bnothing\b/,
  /\bthat'?s all\b/,
  /\bthat is all\b/,
];

const CHANGE_PATTERNS: RegExp[] = [
  /\bchange\b/,
  /\bchanges\b/,
  /\bmodify\b/,
  /\badjust\b/,
  /\bupdate\b/,
  /\binstead\b/,
  /\bdifferent\b/,
  /\bactually\b/,
  /\bmake it\b/,
  /\bswap\b/,
  /\breplace\b/,
  /\badd\b/,
  /\bremove\b/,
  /\binclude\b/,
  /\bexclude\b/,
  /\bi'?d like\b/,
  /\bi want\b/,
  /\bprefer\b/,
  /\bbut\b/,
];

export function detectUserIntent(text: string): UserIntent {
  const normalized = text
    .toLowerCase()
    .replace(/[’‘]/g, "'")
    .replace(/[^a-z0-9'\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  if (!normalized) {
    return 'none';
  }

  if (REJECT_PATTERNS.some((pattern) => pattern.test(normalized))) {
    return 'reject';
  }
  if (CHANGE_PATTERNS.some((pattern) => pattern.test(normalized))) {
    return 'change';
  }
  if (CONFIRM_PATTERNS.some((pattern) => pattern.test(normalized))) {
    return 'confirm';
  }
  return 'none';
}

export function initialState(initialPrompt: string | null): TripWorkspaceState {
  let profile = emptyProfile();
  const messages: ChatMessage[] = [];

  if (initialPrompt) {
    messages.push({
      id: crypto.randomUUID(),
      role: 'user',
      content: initialPrompt,
      createdAt: now(),
    });
    profile = applyUpdates(profile, extractFromMessage(initialPrompt, profile));
  }

  const complete = isCoreComplete(profile);

  return {
    messages,
    profile,
    collectionStatus: complete ? 'confirming' : 'collecting',
    currentQuestion: complete ? null : selectNextQuestion(profile, new Set()),
    isSending: false,
    editField: null,
    skippedFields: new Set(),
    researchRuns: [],
    researchResult: null,
    researchError: null,
  };
}

export function buildResearchSummaryForProfile(profile: TripProfile): string {
  return buildTripSummary(profile);
}

export function hasMeaningfulResult(result: ResearchResult | null): boolean {
  if (!result) {
    return false;
  }
  return Boolean(
    result.destinationOverview ||
      result.attractions.length > 0 ||
      result.transportation ||
      result.accommodation ||
      result.practicalInfo ||
      result.budgetEstimate
  );
}
