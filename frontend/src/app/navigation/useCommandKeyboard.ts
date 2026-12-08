import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { CommandItem } from "./useCommandItems";

export function useCommandKeyboard(items: readonly CommandItem[], choose: (item: CommandItem) => void, close: () => void) {
  const [activeIndex, setActive] = useState(0);
  const active = Math.max(0, Math.min(activeIndex, items.length - 1));
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const id = window.setTimeout(() => inputRef.current?.focus(), 0);
    return () => window.clearTimeout(id);
  }, []);

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive(Math.min(active + 1, Math.max(0, items.length - 1)));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive(Math.max(active - 1, 0));
    } else if (event.key === "Enter") {
      const current = items[active];
      if (current) {
        event.preventDefault();
        choose(current);
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  }

  return { active, setActive, inputRef, onKeyDown };
}
