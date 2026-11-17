import type { ChatMessage, ExtractedTripDetails, TripContext } from '../types';

export const INITIAL_PROMPT_STORAGE_KEY = 'planmytravel:initial-prompt';
export const MOCK_RESPONSE_DELAY_MS = 900;

const MONTHS = [
  'january',
  'february',
  'march',
  'april',
  'may',
  'june',
  'july',
  'august',
  'september',
  'october',
  'november',
  'december',
];

const MONTH_LABELS: Record<string, string> = {
  january: 'January',
  february: 'February',
  march: 'March',
  april: 'April',
  may: 'May',
  june: 'June',
  july: 'July',
  august: 'August',
  september: 'September',
  october: 'October',
  november: 'November',
  december: 'December',
};

const INTEREST_KEYWORDS: [string, string][] = [
  ['scenery', 'Scenery'],
  ['beach', 'Beaches'],
  ['beaches', 'Beaches'],
  ['coast', 'Coast'],
  ['mountain', 'Mountains'],
  ['mountains', 'Mountains'],
  ['nature', 'Nature'],
  ['food', 'Local food'],
  ['culinary', 'Local food'],
  ['culture', 'Culture'],
  ['cultural', 'Culture'],
  ['history', 'History'],
  ['historical', 'History'],
  ['museum', 'Museums'],
  ['museums', 'Museums'],
  ['temple', 'Temples'],
  ['shrine', 'Temples'],
  ['adventure', 'Adventure'],
  ['wildlife', 'Wildlife'],
  ['architecture', 'Architecture'],
  ['nightlife', 'Nightlife'],
  ['shopping', 'Shopping'],
  ['relaxation', 'Relaxation'],
];

export function extractTripDetails(prompt: string): ExtractedTripDetails {
  const text = prompt.trim();
  const lower = text.toLowerCase();

  const destinationMatch = text.match(
    /\b(?:to|in|visiting?|exploring?)\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*)\b/i
  );
  const destination = destinationMatch ? destinationMatch[1] : null;

  const durationMatch = text.match(/(\d+)\s*[-–]?\s*(day|night)s?\b/i);
  const duration = durationMatch
    ? `${durationMatch[1]} day${durationMatch[1] === '1' ? '' : 's'}`
    : null;

  const interests: string[] = [];
  for (const [keyword, label] of INTEREST_KEYWORDS) {
    if (lower.includes(keyword) && !interests.includes(label)) {
      interests.push(label);
    }
  }

  return { destination, duration, interests };
}

export function buildTripContext(prompt: string): TripContext {
  const details = extractTripDetails(prompt);
  return {
    destination: details.destination,
    duration: details.duration,
    interests: details.interests,
    status: 'collecting',
  };
}

function extractMonth(text: string): string | null {
  for (const month of MONTHS) {
    if (text.includes(month)) {
      return MONTH_LABELS[month];
    }
  }
  return null;
}

function initialGreeting(context: TripContext): string {
  const parts: string[] = ['That sounds wonderful!'];

  if (context.destination) {
    parts.push(`I can help you plan your ${context.destination} trip`);
  } else {
    parts.push('I can help you plan your trip');
  }

  if (context.interests.length > 0) {
    parts.push(`focused on ${context.interests.join(', ').toLowerCase()}`);
  }

  parts.push(
    ". Let's start by understanding a few details so I can make the recommendations more relevant."
  );
  parts.push(' Which month are you thinking of traveling?');

  return parts.join(' ');
}

function monthFollowUp(latest: string, context: TripContext): string {
  const month = extractMonth(latest);
  const destinationPart = context.destination
    ? ` to ${context.destination}`
    : '';
  const monthPart = month
    ? ` ${month} is a great time to travel${destinationPart}.`
    : '';

  return `Thanks for sharing${monthPart} Who will be traveling with you — solo, as a couple, or with family or friends?`;
}

function companionFollowUp(): string {
  return `Got it. Traveling with others changes the rhythm of a trip in the best way.\n\nIs there a particular pace you prefer — packed with experiences, or more relaxed with free days?`;
}

function defaultFollowUp(): string {
  return `I've noted that. Is there anything else you'd like to adjust — the pace, your interests, or specific experiences you don't want to miss?`;
}

export function generateMockResponse(
  messages: ChatMessage[],
  context: TripContext
): string {
  const userMessages = messages.filter((message) => message.role === 'user');
  const assistantCount = messages.filter(
    (message) => message.role === 'assistant'
  ).length;
  const latest =
    userMessages[userMessages.length - 1]?.content.toLowerCase() ?? '';

  if (assistantCount === 0) {
    return initialGreeting(context);
  }

  if (assistantCount === 1) {
    return monthFollowUp(latest, context);
  }

  if (assistantCount === 2) {
    return companionFollowUp();
  }

  return defaultFollowUp();
}
