'use client';

import React, { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';

export const inputClass =
  'mt-2 h-11 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-3 text-sm outline-none focus:ring-2 focus:ring-[hsl(var(--ring)/.4)]';
export const textClass = cn(inputClass, 'h-auto min-h-24 py-3 leading-6');

/** A dialog that closes with Escape, keeps the keyboard inside, and gives the focus back afterwards. */
export function Modal({ title, onClose, wide, children }: { title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close.current();
      if (e.key !== 'Tab' || !box.current) return;
      const stops = Array.from(box.current.querySelectorAll<HTMLElement>('button, a[href], input, select, textarea')).filter((x) => !x.hasAttribute('disabled'));
      const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
      if (stops.length && (document.activeElement === edge || document.activeElement === box.current)) {
        e.preventDefault();
        (e.shiftKey ? stops[stops.length - 1] : stops[0]).focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); before?.focus?.(); };
  }, []);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-[hsl(var(--overlay)/.42)] p-4">
      <div ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby={id}
        className={cn('w-full rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-6 shadow-2xl outline-none', wide ? 'max-w-3xl' : 'max-w-md')}>
        <div className="flex items-start justify-between gap-4">
          <h2 id={id} className="text-xl font-bold">{title}</h2>
          <button type="button" aria-label="Close" data-testid="button-close-modal" onClick={onClose} className="rounded-lg p-1 text-[hsl(var(--muted-foreground))] hover:bg-[hsl(var(--muted))]">
            <X size={18} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
