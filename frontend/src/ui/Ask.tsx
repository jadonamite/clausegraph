'use client';
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react';
import { AppShell, Caret, StepNav } from './app/AppShell';
import { Sheet } from './app/Sheet';
import { PillButton } from './kit/PillButton';
import type { AskResult, Card, ClauseDetail, Link, Version } from './types';

// Empty when FastAPI serves the page itself; the API's origin when the page is hosted elsewhere.
const API = process.env.NEXT_PUBLIC_CLAUSEGRAPH_API ?? '';

const EXAMPLES: { q: string; asOf?: string }[] = [
  { q: 'Under the NEON distributor agreement, when does the term end?', asOf: '1997-06-01' },
  { q: 'Under the NEON distributor agreement, when does the term end?' },
  { q: "What does Federated's services agreement say about administration and risk management?", asOf: '2005-06-01' },
  { q: 'Which contracts let a party assign the agreement in connection with a change of control?' },
  { q: 'What does the Acme rocket fuel agreement say about lunar royalties?' },
];

// What the server does while a question is open, in order. Shown as it works; the reply ends it.
const STEPS = ['Reading the question', 'Checking the library can answer it', 'Routing to the contract', 'Ranking its clauses', 'Writing a cited answer'];
const STEP_MS = [2500, 6000, 3000, 3000];

type View = 'ask' | 'working' | 'answer';

export function Ask() {
  const [view, setView] = useState<View>('ask');
  const [question, setQuestion] = useState('');
  const [asOf, setAsOf] = useState('');
  const [result, setResult] = useState<AskResult | null>(null);
  const [error, setError] = useState('');
  const [now, setNow] = useState(0);
  const [card, setCard] = useState<Card | null>(null);
  const [detail, setDetail] = useState<ClauseDetail | null>(null);
  const [library, setLibrary] = useState('');
  const timers = useRef<number[]>([]);

  useEffect(() => {
    fetch(`${API}/health`).then((r) => r.json()).then((h) => setLibrary(`${h.contracts} contracts, ${h.amendments} amendments in the library.`)).catch(() => {});
  }, []);

  const home = () => { setView('ask'); setResult(null); setError(''); };

  async function run(q = question, d = asOf) {
    if (!q.trim()) return;
    setQuestion(q); setAsOf(d); setError(''); setNow(0); setView('working');
    let t = 0;
    timers.current = STEP_MS.map((ms, i) => window.setTimeout(() => setNow(i + 1), (t += ms)));
    try {
      const r = await fetch(`${API}/ask`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ question: q.trim(), as_of: d || null }) });
      const j = await r.json();
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'The question could not be read.');
      setResult(j); setView('answer');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e)); setView('ask');
    } finally {
      timers.current.forEach(clearTimeout);
    }
  }

  async function openClause(id: string) {
    setDetail(null);
    const r = await fetch(`${API}/clause/${encodeURIComponent(id)}${result?.as_of ? `?as_of=${result.as_of}` : ''}`);
    if (r.ok) setDetail(await r.json());
  }

  const shell = (step: string, children: ReactNode, actions?: ReactNode, nav?: ReactNode) => (
    <AppShell step={step} nav={nav} actions={actions} onHome={home} contracts={library}>{children}</AppShell>
  );

  if (view === 'working') {
    return shell('working', (
      <>
        <div className="ap-head">
          <p className="ap-eyebrow">{asOf ? `As of ${asOf}` : 'In force today'}</p>
          <h1 className="ap-title">Reading the library</h1>
          <p className="ap-sub">{question}</p>
        </div>
        <ol className="ap-steps" aria-live="polite">
          {STEPS.map((s, i) => (
            <li key={s} className={i < now ? 'is-done' : i === now ? 'is-now' : ''}>
              <span className="ap-tick">{i < now && <Tick />}</span>{s}
            </li>
          ))}
        </ol>
      </>
    ), undefined, <StepNav n={2} total={3} />);
  }

  if (view === 'answer' && result) {
    if (result.refused) {
      return shell('refused', (
        <>
          <div className="ap-head">
            <p className="ap-eyebrow">No answer</p>
            <h1 className="ap-title">Nothing in the library covers this</h1>
            <span className="ap-call is-stop">Refused</span>
            <p className="ap-sub">{result.reason}</p>
          </div>
          {result.answerable?.terms?.length ? (
            <div className="ap-group">
              <p className="ap-label">What the library holds, term by term</p>
              <div className="ap-rows">
                {result.answerable.terms.map((t) => (
                  <div className="ap-row" key={t.term}><span>{t.term}</span><b className={t.status === 'missing' ? '' : 'is-good'}>{t.status === 'missing' ? 'Not found' : 'Found'}</b></div>
                ))}
              </div>
            </div>
          ) : null}
        </>
      ), <PillButton onClick={home}>Ask another question</PillButton>, <StepNav onBack={home} n={3} total={3} />);
    }
    const ok = result.citations?.ok;
    return shell('answer', (
      <>
        <div className="ap-head">
          <p className="ap-eyebrow">{result.as_of ? `Wording as of ${result.as_of}` : 'Wording in force today'}</p>
          {result.citations?.quoted
            ? <span className="ap-call is-renegotiate">Quoted from the clauses</span>
            : <span className={`ap-call ${ok ? 'is-pay' : 'is-stop'}`}>{ok ? 'Every sentence cited' : 'Citation check failed'}</span>}
        </div>
        <p className="cg-answer">{cite(result.answer, (n) => setCard(result.cards.find((c) => c.n === n) ?? null))}</p>
        <div className="ap-group">
          <p className="ap-label">Clauses</p>
          <div className="ap-rows">
            {result.cards.map((c) => (
              <button type="button" className="ap-row" key={c.n} onClick={() => setCard(c)}>
                <span className="cg-row-main">
                  <span className="cg-n">{c.n}</span>
                  <span>
                    <b>{c.section}</b>
                    <small>{c.contract}</small>
                    {c.status !== 'original' && <span className={`cg-badge ${badge(c.status)}`}>{STATUS[c.status] ?? c.status}</span>}
                  </span>
                </span>
                <Caret />
              </button>
            ))}
          </div>
        </div>
        <p className="cg-meta">
          <span>{result.route?.length ? `Routed via ${result.route[0].replace(/^\w+: /, '')}` : 'Searched every contract'}</span>
          <span>{result.seconds?.toFixed(1)} s</span>
        </p>
        <ClauseSheet card={card} onClose={() => setCard(null)} onOpen={openClause} asOf={result.as_of} />
        <DetailSheet detail={detail} onClose={() => setDetail(null)} onOpen={openClause} />
      </>
    ), <PillButton onClick={home}>Ask another question</PillButton>, <StepNav onBack={home} n={3} total={3} />);
  }

  return shell('ask', (
    <>
      <div className="ap-head">
        <p className="ap-eyebrow">Contract library</p>
        <h1 className="ap-title">Ask the contracts</h1>
        <p className="ap-sub">The clauses that answer your question, in the wording in force on the date you pick.</p>
      </div>
      <div className="ap-group">
        <label className="ap-label" htmlFor="q">Question</label>
        <textarea id="q" className="ap-input" value={question} placeholder="Under the NEON distributor agreement, when does the term end?"
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); run(); } }} />
      </div>
      <div className="ap-group">
        <label className="ap-label" htmlFor="d">As of (optional)</label>
        <input id="d" className="ap-input" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        <p className={`ap-hint ${error ? 'is-bad' : ''}`}>{error || 'Leave empty for the wording in force today.'}</p>
      </div>
      <div className="ap-group cg-examples">
        <p className="ap-label">Try one</p>
        <div className="ap-rows">
          {EXAMPLES.map((e, i) => (
            <button type="button" className="ap-row" key={i} onClick={() => run(e.q, e.asOf ?? '')}>
              <span>{e.q}{e.asOf && <small>as of {e.asOf}</small>}</span><Caret />
            </button>
          ))}
        </div>
      </div>
    </>
  ), <PillButton onClick={() => run()} disabled={!question.trim()}>Ask</PillButton>, <StepNav n={1} total={3} />);
}

const STATUS: Record<string, string> = { amended: 'Amended wording in force', added: 'Added by amendment', 'original (later amended)': 'Original wording, amended later' };
const badge = (s: string) => (s === 'amended' || s === 'added' ? 'is-amended' : s.startsWith('original (') ? 'is-later' : '');

function cite(text: string, open: (n: number) => void) {
  const parts = text.split(/(\[\d+(?:\s*,\s*\d+)*\])/g);
  return parts.map((p, i) => {
    const m = p.match(/^\[(.+)\]$/);
    if (!m) return <Fragment key={i}>{p}</Fragment>;
    return <Fragment key={i}>{m[1].split(',').map((n) => <button type="button" className="cg-cite" key={n} onClick={() => open(Number(n))}>{n.trim()}</button>)}</Fragment>;
  });
}

function Timeline({ versions, asOf }: { versions: Version[]; asOf?: string | null }) {
  const live = (v: Version) => (!asOf || !v.effective || v.effective <= asOf) && (!v.replaced || (!!asOf && v.replaced > asOf));
  return (
    <ul className="cg-time">
      {versions.map((v) => (
        <li key={v.wording_id} className={live(v) ? 'is-live' : ''}>
          {v.effective ?? '?'} · {v.kind === 'original' ? 'Original' : v.amendment ?? v.kind}
          {v.replaced && <small> — replaced {v.replaced}</small>}
        </li>
      ))}
    </ul>
  );
}

function Chips({ links, onOpen }: { links: { defined_terms: Link[]; refers_to: Link[] }; onOpen: (id: string) => void }) {
  if (!links.defined_terms.length && !links.refers_to.length) return null;
  return (
    <>
      <p className="cg-sheet-h">Defined terms and cited sections</p>
      <div className="cg-chips">
        {links.defined_terms.map((d) => <button type="button" className="cg-chip" key={d.id} title={d.text.slice(0, 200)} onClick={() => onOpen(d.id)}>{d.name}</button>)}
        {links.refers_to.map((d) => <button type="button" className="cg-chip is-ref" key={d.id} onClick={() => onOpen(d.id)}>§ {d.name}</button>)}
      </div>
    </>
  );
}

function ClauseSheet({ card, onClose, onOpen, asOf }: { card: Card | null; onClose: () => void; onOpen: (id: string) => void; asOf?: string | null }) {
  return (
    <Sheet open={!!card} onClose={onClose} title={card ? `${card.n}. ${card.section}` : ''}>
      {card && (
        <>
          <p>{card.contract}{card.dated ? `, ${card.dated}` : ''}{card.status !== 'original' && <><br /><span className={`cg-badge ${badge(card.status)}`}>{STATUS[card.status] ?? card.status}</span></>}</p>
          <pre className="cg-text">{card.text}</pre>
          {card.amendment_notes.map((n, i) => <p className="cg-note" key={i}><b>Amendment, effective {n.effective}</b>{n.text}</p>)}
          <Chips links={card.links} onOpen={onOpen} />
          {card.versions.length > 0 && <><p className="cg-sheet-h">Versions</p><Timeline versions={card.versions} asOf={asOf} /></>}
          <p className="cg-sheet-h">How the graph found it</p>
          <p className="ap-mono">{card.path.join(' → ')} · chars {card.start}–{card.end}</p>
        </>
      )}
    </Sheet>
  );
}

function DetailSheet({ detail, onClose, onOpen }: { detail: ClauseDetail | null; onClose: () => void; onOpen: (id: string) => void }) {
  return (
    <Sheet open={!!detail} onClose={onClose} title={detail?.name ?? ''}>
      {detail && (
        <>
          <p>{detail.type}{detail.contract ? ` · ${detail.contract}` : ''}{detail.status !== 'original' && <><br /><span className={`cg-badge ${badge(detail.status)}`}>{STATUS[detail.status] ?? detail.status}</span></>}</p>
          <pre className="cg-text">{detail.text || 'No text stored for this entity.'}</pre>
          {detail.links && <Chips links={detail.links} onOpen={onOpen} />}
          {detail.versions && detail.versions.length > 0 && (
            <>
              <p className="cg-sheet-h">Versions</p>
              {detail.versions.map((v) => (
                <p className="cg-note" key={v.wording_id}><b>{v.relation === 'AMENDED_BY' ? 'Amendment note' : v.kind} · {v.effective}{v.replaced ? ` · replaced ${v.replaced}` : ''}</b>{(v.text ?? '').slice(0, 1200)}</p>
              ))}
            </>
          )}
        </>
      )}
    </Sheet>
  );
}

// Phosphor Check, bold weight.
const Tick = () => (
  <svg viewBox="0 0 256 256" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M232.49,80.49l-128,128a12,12,0,0,1-17,0l-56-56a12,12,0,1,1,17-17L96,183,215.51,63.51a12,12,0,0,1,17,17Z" /></svg>
);
