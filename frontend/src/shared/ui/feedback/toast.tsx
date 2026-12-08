// What just happened, and the one action that can take it back. A change that lands somewhere the reader is not looking
// says so here instead of moving them: the toast names the change, offers Undo while it is still possible, and goes by
// itself so a screen is never left with a message nobody dismissed.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

export type ToastAction = { label: string; run: () => void };
export type ToastInput = { message: string; action?: ToastAction; timeoutMs?: number };
type Toast = ToastInput & { id: number };

const ToastContext = createContext<{ show: (toast: ToastInput) => void } | null>(null);

export function useToast() {
  const value = useContext(ToastContext);
  if (value === null) throw new Error("useToast needs a ToastProvider above it");
  return value;
}

/** How long a toast stays before it goes on its own: long enough to read it and reach Undo, short enough not to pile up. */
const DEFAULT_TIMEOUT_MS = 8000;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Map<number, number>());

  const dismiss = useCallback((id: number) => {
    const timer = timers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timers.current.delete(id);
    }
    setToasts((list) => list.filter((t) => t.id !== id));
  }, []);

  const show = useCallback(
    (toast: ToastInput) => {
      const id = nextId.current++;
      setToasts((list) => [...list, { ...toast, id }]);
      timers.current.set(id, window.setTimeout(() => dismiss(id), toast.timeoutMs ?? DEFAULT_TIMEOUT_MS));
    },
    [dismiss],
  );

  // A provider that unmounts takes its timers with it, so nothing fires into a screen that is gone.
  useEffect(() => {
    const pending = timers.current;
    return () => {
      for (const timer of pending.values()) window.clearTimeout(timer);
      pending.clear();
    };
  }, []);

  return (
    <ToastContext.Provider value={{ show }}>
      {children}
      {/* One live region for the page: a reader hears the change without the screen moving under them. */}
      <div role="region" aria-label="Notifications" className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex flex-col items-center gap-2 px-4">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className="tx-panel pointer-events-auto flex w-full max-w-md flex-wrap items-center gap-3 px-4 py-3 text-sm shadow-lg"
          >
            <span className="min-w-0 flex-1 text-fg">{t.message}</span>
            {t.action !== undefined && (
              <button
                type="button"
                onClick={() => {
                  t.action?.run();
                  dismiss(t.id);
                }}
                className="inline-flex min-h-6 items-center rounded-md px-2 text-sm font-medium text-accent underline hover:opacity-80"
              >
                {t.action.label}
              </button>
            )}
            <button
              type="button"
              onClick={() => dismiss(t.id)}
              aria-label="Dismiss notification"
              className="inline-flex min-h-6 items-center rounded-md px-2 text-xs text-fg-muted hover:text-fg"
            >
              Dismiss
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
