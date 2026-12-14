'use client';
import { useState, type ReactNode } from 'react';
import { Mark } from '../Mark';
import { Sheet } from './Sheet';
import './app.css';

function Menu({ onHome, contracts }: { onHome: () => void; contracts?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="ap-menu" aria-label="Menu" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        {/* Phosphor List, bold weight. */}
        <svg viewBox="0 0 256 256" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M228,128a12,12,0,0,1-12,12H40a12,12,0,0,1,0-24H216A12,12,0,0,1,228,128ZM40,76H216a12,12,0,0,0,0-24H40a12,12,0,0,0,0,24ZM216,180H40a12,12,0,0,0,0,24H216a12,12,0,0,0,0-24Z" /></svg>
      </button>
      <Sheet open={open} onClose={() => setOpen(false)} title="Menu" hideTitle>
        <nav className="ap-menu-list" aria-label="Menu">
          <a href="/" onClick={(e) => { e.preventDefault(); setOpen(false); onHome(); }}>Ask a question</a>
          <a href="/docs">API reference</a>
        </nav>
        {contracts && <p className="ap-hint">{contracts}</p>}
      </Sheet>
    </>
  );
}

/** Back on the left and the step bars beside it. */
export function StepNav({ onBack, n, total, disabled }: { onBack?: () => void; n: number; total: number; disabled?: boolean }) {
  return (
    <div className="ap-nav">
      {onBack && (
        <button type="button" className="ap-back" disabled={disabled} onClick={onBack} aria-label="Back">
          {/* Phosphor CaretLeft, bold weight. */}
          <svg viewBox="0 0 256 256" width="18" height="18" fill="currentColor" aria-hidden="true"><path d="M168.49,199.51a12,12,0,0,1-17,17l-80-80a12,12,0,0,1,0-17l80-80a12,12,0,0,1,17,17L97,128Z" /></svg>
        </button>
      )}
      <div className="st-progress" role="progressbar" aria-valuemin={1} aria-valuemax={total} aria-valuenow={n} aria-valuetext={`Step ${n} of ${total}`}>
        {Array.from({ length: total }, (_, i) => <span key={i} className={i < n ? 'is-on' : ''} />)}
      </div>
    </div>
  );
}

/** One card, three zones: header and `nav` on top, content centred, `actions` pinned at the bottom. */
export function AppShell({ children, step, nav, actions, onHome, contracts }: {
  children: ReactNode; step?: string; nav?: ReactNode; actions?: ReactNode; onHome: () => void; contracts?: string;
}) {
  return (
    <div className="ap">
      <div className="ap-panel">
        <div className="ap-top">
          <header className="ap-bar">
            <a className="ap-brand" href="/" aria-label="ClauseGraph home" onClick={(e) => { e.preventDefault(); onHome(); }}><Mark size={28} /><span>ClauseGraph</span></a>
            <Menu onHome={onHome} contracts={contracts} />
          </header>
          {nav}
        </div>
        <main className="ap-mid">
          <div className="ap-center" key={step}>{children}</div>
        </main>
        {/* Keyed by step so a click that changes the screen can't land on the next screen's button. */}
        {actions && <div className="ap-dock" key={step}>{actions}</div>}
      </div>
    </div>
  );
}

export const Caret = () => (
  <svg className="ap-caret" viewBox="0 0 256 256" width="16" height="16" fill="currentColor" aria-hidden="true"><path d="M184.49,136.49l-80,80a12,12,0,0,1-17-17L159,128,87.51,56.49a12,12,0,1,1,17-17l80,80A12,12,0,0,1,184.49,136.49Z" /></svg>
);
