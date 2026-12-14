'use client';
import { useEffect, useRef, useState, type ReactNode } from 'react';

/** A panel that rises from the bottom on phones and sits centred on wider screens. Closes on Escape, the backdrop or Done. */
export function Sheet({ open, onClose, title, children, hideTitle = false }: { open: boolean; onClose: () => void; title: string; children: ReactNode; hideTitle?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className="ap-sheet" aria-label={title} onClose={onClose} onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="ap-sheet-in">
        <span className="ap-sheet-grip" aria-hidden="true" />
        {!hideTitle && <h2 className="ap-sheet-title">{title}</h2>}
        <div className="ap-sheet-body">{children}</div>
        <button type="button" className="ap-sheet-done" onClick={onClose}>Done</button>
      </div>
    </dialog>
  );
}

/** A quiet link that opens its content in a sheet. */
export function Details({ children, label, title }: { children: ReactNode; label: string; title: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="ap-more" aria-haspopup="dialog" onClick={() => setOpen(true)}>{label}</button>
      <Sheet open={open} onClose={() => setOpen(false)} title={title}>{children}</Sheet>
    </>
  );
}
