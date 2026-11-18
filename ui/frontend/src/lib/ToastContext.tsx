import React, { createContext, useCallback, useContext, useState } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';

export type ToastVariant = 'success' | 'error' | 'warning' | 'info';

interface ToastItem {
  id: number;
  variant: ToastVariant;
  message: string;
  title?: string;
}

interface ToastContextValue {
  notify: (message: string, variant?: ToastVariant, title?: string) => void;
  success: (message: string, title?: string) => void;
  error: (message: string, title?: string) => void;
  warning: (message: string, title?: string) => void;
  info: (message: string, title?: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

let nextToastId = 1;

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const notify = useCallback(
    (message: string, variant: ToastVariant = 'info', title?: string) => {
      const id = nextToastId++;
      setToasts((prev) => [...prev.slice(-4), { id, variant, message, title }]);
      const duration = variant === 'error' ? 7500 : 4500;
      window.setTimeout(() => dismiss(id), duration);
    },
    [dismiss]
  );

  const value: ToastContextValue = {
    notify,
    success: (msg, title) => notify(msg, 'success', title),
    error: (msg, title) => notify(msg, 'error', title),
    warning: (msg, title) => notify(msg, 'warning', title),
    info: (msg, title) => notify(msg, 'info', title),
  };

  const styles: Record<ToastVariant, { wrap: string; icon: React.ReactNode }> = {
    success: {
      wrap: 'bg-slate-900 border-emerald-500/40 text-emerald-200',
      icon: <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />,
    },
    error: {
      wrap: 'bg-slate-900 border-rose-500/40 text-rose-200',
      icon: <AlertCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />,
    },
    warning: {
      wrap: 'bg-slate-900 border-amber-500/40 text-amber-200',
      icon: <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />,
    },
    info: {
      wrap: 'bg-slate-900 border-sky-500/40 text-sky-200',
      icon: <Info className="w-4 h-4 text-sky-400 shrink-0 mt-0.5" />,
    },
  };

  return (
    <ToastContext.Provider value={value}>
      {children}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 max-w-md w-[calc(100vw-2rem)] pointer-events-none"
        >
          {toasts.map((t) => {
            const cfg = styles[t.variant];
            return (
              <div
                key={t.id}
                role={t.variant === 'error' ? 'alert' : 'status'}
                className={`pointer-events-auto border rounded-xl px-4 py-3 shadow-2xl flex items-start gap-3 text-sm ${cfg.wrap}`}
              >
                {cfg.icon}
                <div className="flex-1 min-w-0">
                  {t.title && <div className="font-semibold text-slate-100 text-xs mb-0.5">{t.title}</div>}
                  <div className="text-xs leading-relaxed break-words text-slate-200">{t.message}</div>
                </div>
                <button
                  type="button"
                  onClick={() => dismiss(t.id)}
                  aria-label="Đóng thông báo"
                  className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </ToastContext.Provider>
  );
};

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error('useToast must be used within ToastProvider');
  }
  return ctx;
}
