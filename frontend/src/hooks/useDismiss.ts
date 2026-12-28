import { useEffect, type RefObject } from 'react';

/** Closes a floating menu on a click outside it and on Escape. */
export function useDismiss(ref: RefObject<HTMLElement>, onClose: () => void): void {
  useEffect(() => {
    const click = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', click);
    document.addEventListener('keydown', key);
    return () => { document.removeEventListener('mousedown', click); document.removeEventListener('keydown', key); };
  }, [ref, onClose]);
}
