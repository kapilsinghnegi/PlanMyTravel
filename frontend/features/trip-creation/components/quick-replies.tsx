'use client';

import type { TripQuestion } from '@/features/trip-creation/types';
import { Button } from '@/components/ui/button';

interface QuickRepliesProps {
  question: TripQuestion;
  onSelect: (value: string) => void;
  disabled?: boolean;
}

export function QuickReplies({
  question,
  onSelect,
  disabled,
}: QuickRepliesProps) {
  if (question.quickReplies.length === 0) {
    return null;
  }

  return (
    <div className="flex flex-wrap gap-2 pt-2">
      {question.quickReplies.map((reply) => (
        <Button
          key={reply}
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled}
          onClick={() => onSelect(reply)}
          className="text-xs whitespace-nowrap"
        >
          {reply}
        </Button>
      ))}
    </div>
  );
}
