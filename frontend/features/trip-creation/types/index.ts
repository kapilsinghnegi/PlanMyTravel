export type MessageRole = 'user' | 'assistant';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: Date;
}

export type TripPlanningStatus = 'collecting' | 'complete';

export interface TripContext {
  destination: string | null;
  duration: string | null;
  interests: string[];
  status: TripPlanningStatus;
}

export interface ExtractedTripDetails {
  destination: string | null;
  duration: string | null;
  interests: string[];
}
