'use client';

import { useRef } from 'react';
import { Send } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface ChatInputProps {
  value: string;
  onChange: (value: string) => void;
  onSend: (content: string) => void;
  disabled?: boolean;
}

export function ChatInput({
  value,
  onChange,
  onSend,
  disabled,
}: ChatInputProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  function handleChange(event: React.ChangeEvent<HTMLTextAreaElement>) {
    onChange(event.target.value);
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  }

  function handleSend() {
    const content = value.trim();
    if (!content || disabled) {
      return;
    }
    onSend(content);
    onChange('');
    textareaRef.current?.focus();
  }

  return (
    <div className="border-border bg-background/80 flex shrink-0 items-center gap-2 border-t p-2.5 backdrop-blur-md">
      <textarea
        ref={textareaRef}
        aria-label="Message"
        value={value}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        placeholder="Type your message…"
        className="placeholder:text-muted-foreground min-h-11 flex-1 resize-none bg-transparent text-sm leading-6 outline-none"
      />
      <Button
        type="button"
        onClick={handleSend}
        disabled={disabled || !value.trim()}
        size="sm"
        className="size-10 rounded-full"
      >
        <Send size={16} />
      </Button>
    </div>
  );
}
