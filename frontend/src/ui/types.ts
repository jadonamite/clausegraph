// The shapes clausegraph/api.py returns.
export type Link = { id: string; name: string; text: string };
export type Version = {
  wording_id: string; name: string; kind: string; amendment: string | null; effective: string | null; replaced: string | null;
  relation?: string; text?: string;
};
export type Card = {
  n: number; contract: string; agreement_id: string; dated: string | null; section_id: string | null; section: string;
  status: string; source_id: string; start: number; end: number; text: string; versions: Version[];
  amendment_notes: { name: string; effective: string; text: string }[];
  links: { defined_terms: Link[]; refers_to: Link[] }; path: string[]; score: number; cosine: number;
};
export type Term = { term: string; status: string };
export type AskResult = {
  question: string; refused: boolean; answer: string; reason?: string; as_of?: string | null;
  answerable?: { verdict: string; terms: Term[] }; route?: string[]; cards: Card[];
  citations?: { ok: boolean | null; quoted?: boolean }; seconds?: number;
};
export type ClauseDetail = {
  id: string; type: string; name: string; contract: string | null; status: string; text: string;
  versions?: Version[]; links?: { defined_terms: Link[]; refers_to: Link[] };
};
