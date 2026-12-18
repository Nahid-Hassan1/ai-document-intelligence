// Typed client for the FastAPI backend (through the /api/backend proxy).

export type DocStatus = "queued" | "processing" | "completed" | "needs_review" | "failed";

export interface DocEvent {
  event: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface Doc {
  id: string;
  batch_id: string | null;
  filename: string;
  file_type: string | null;
  document_kind: "invoice" | "ledger";
  size_bytes: number;
  status: DocStatus;
  stage: string | null;
  progress: number;
  error_stage: string | null;
  error_code: string | null;
  error_message: string | null;
  attempts: number;
  page_count: number | null;
  used_ocr: boolean | null;
  ocr_confidence: number | null;
  warnings: string[];
  timings_ms: Record<string, number>;
  llm_provider: string | null;
  llm_model: string | null;
  prompt_version: string | null;
  invoice_count: number;
  created_at: string;
  history?: DocEvent[];
}

export interface Issue {
  code: string;
  severity: "error" | "warning" | "info";
  field: string | null;
  message: string;
}

export interface LineItem {
  position?: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
  confidence?: number;
}

export interface CorrectionEntry {
  field: string;
  old_value: string | null;
  new_value: string | null;
  corrected_by: string | null;
  reason: string | null;
  created_at: string;
}

export interface Invoice {
  id: string;
  document_id: string;
  position: number;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  confidence: Record<string, number>;
  evidence: Record<string, string>;
  extraction_warnings: string[];
  pages: number[];
  validation_status: "valid" | "needs_review";
  reviewed: boolean;
  line_items: LineItem[];
  issues: Issue[];
  corrections: CorrectionEntry[];
}

export interface Page {
  page_index: number;
  label: string;
  method: string;
  text: string;
  ocr_confidence: number | null;
}

export interface SearchHit {
  score: number;
  invoice: Invoice;
  filename: string;
  document_status: DocStatus;
}

export interface UploadResponse {
  batch_id: string;
  accepted: number;
  rejected: number;
  items: { filename: string; accepted: boolean; document_id: string | null; error: string | null; identical_to: string | null }[];
}

const BASE = "/api/backend/api/v1";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store", ...init });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  upload: (files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<UploadResponse>("/documents", { method: "POST", body: form });
  },
  documents: (params: Record<string, string> = {}) => request<Doc[]>(`/documents?${new URLSearchParams(params)}`),
  document: (id: string) => request<Doc>(`/documents/${id}`),
  results: (id: string) => request<{ document: Doc; invoices: Invoice[] }>(`/documents/${id}/results`),
  pages: (id: string) => request<Page[]>(`/documents/${id}/pages`),
  ledger: (id: string) => request<{ rows: Record<string, string | number | null>[] }>(`/documents/${id}/ledger`),
  fileUrl: (id: string) => `${BASE}/documents/${id}/file`,
  reprocess: (id: string) => request<Doc>(`/documents/${id}/reprocess`, { method: "POST" }),
  reprocessFailed: () => request<{ requeued: number }>(`/documents/reprocess-failed`, { method: "POST" }),
  remove: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),
  correct: (id: string, body: { fields: Record<string, string | null>; line_items?: LineItem[]; corrected_by?: string; reason?: string }) =>
    request<Invoice>(`/invoices/${id}`, json("PATCH", body)),
  approve: (id: string, approved_by?: string) => request<Invoice>(`/invoices/${id}/approve`, json("POST", { approved_by })),
  search: (params: Record<string, string>) => request<SearchHit[]>(`/search?${new URLSearchParams(params)}`),
  compare: (left: string, right: string) =>
    request<Comparison>(`/verify/compare`, json("POST", { left_invoice_id: left, right_invoice_id: right })),
  reconcile: (documentIds: string[], ledgerId: string) =>
    request<Reconciliation>(`/verify/reconcile`, json("POST", { document_ids: documentIds, ledger_document_id: ledgerId })),
  stats: () => request<{ documents: Record<string, number>; invoices: Record<string, number>; avg_processing_ms: number | null }>(`/stats`),
};

export interface FieldDiff {
  field: string;
  left: string | number | null;
  right: string | number | null;
  status: "match" | "mismatch" | "missing_left" | "missing_right";
  note: string | null;
}

export interface Comparison {
  left_label: string;
  right_label: string;
  invoice_number: string | null;
  status: "match" | "mismatch";
  fields: FieldDiff[];
  line_item_diffs: string[];
}

export interface Reconciliation {
  matched: Comparison[];
  missing_in_ledger: string[];
  missing_in_documents: string[];
  summary: Record<string, number | string>;
}

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  supplier_name: "Supplier",
  customer_name: "Customer",
  subtotal: "Subtotal",
  tax: "Tax",
  total: "Total",
  currency: "Currency",
};

export function money(v: number | null | undefined, currency?: string | null) {
  if (v === null || v === undefined) return "—";
  return `${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${currency ? ` ${currency}` : ""}`;
}

export function bytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
