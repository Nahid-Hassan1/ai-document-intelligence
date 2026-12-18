"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useState } from "react";
import { Button, Card, Confidence, Empty, ErrorNote, Progress, SeverityBadge, StatusBadge } from "@/components/ui";
import { usePolling } from "@/lib/usePolling";
import { api, FIELD_LABELS, money, type Doc, type Invoice, type LineItem, type Page } from "@/lib/api";

export default function DocumentView() {
  const { id } = useParams<{ id: string }>();
  const [doc, setDoc] = useState<Doc | null>(null);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [pages, setPages] = useState<Page[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"data" | "text" | "history">("data");

  const load = useCallback(async () => {
    try {
      const d = await api.document(id);
      setDoc(d);
      if (d.status !== "queued" && d.status !== "processing") {
        const [r, p] = await Promise.all([api.results(id), api.pages(id)]);
        setInvoices(r.invoices);
        setPages(p);
      }
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [id]);

  const inFlight = doc?.status === "queued" || doc?.status === "processing";
  usePolling(load, !doc || inFlight ? 1500 : null);

  if (!doc) return error ? <ErrorNote message={error} /> : <p className="text-sm text-slate-500">Loading…</p>;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href="/" className="text-xs text-slate-500 hover:underline">← Documents</Link>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{doc.filename}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-slate-600">
            <StatusBadge status={doc.status} />
            <span>{doc.file_type?.toUpperCase()}</span>
            {doc.page_count != null && <span>{doc.page_count} page(s)</span>}
            {doc.used_ocr && <span>OCR{doc.ocr_confidence != null ? ` · quality ${Math.round(doc.ocr_confidence)}%` : ""}</span>}
            {doc.timings_ms?.total != null && <span>{(doc.timings_ms.total / 1000).toFixed(1)} s</span>}
            {doc.llm_model && <span className="text-xs text-slate-500">{doc.llm_provider}/{doc.llm_model} · {doc.prompt_version}</span>}
          </div>
        </div>
        <div className="flex gap-2">
          <a href={api.fileUrl(doc.id)} className="inline-flex items-center rounded-lg px-3 py-1.5 text-sm font-medium ring-1 ring-inset ring-slate-300 hover:bg-slate-50">Original file</a>
          <Button variant="secondary" disabled={inFlight} onClick={async () => { await api.reprocess(doc.id); load(); }}>Reprocess</Button>
        </div>
      </div>

      {inFlight && (
        <Card><Progress value={doc.progress} /><p className="mt-2 text-sm text-slate-600">Working: {doc.stage}…</p></Card>
      )}

      {doc.status === "failed" && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-5">
          <p className="font-medium text-red-800">Processing failed during {doc.error_stage}</p>
          <p className="mt-1 text-sm text-red-700">{doc.error_message}</p>
          <p className="mt-1 text-xs text-red-600">Code: {doc.error_code} · attempts: {doc.attempts}</p>
        </div>
      )}

      {doc.warnings?.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <ul className="list-inside list-disc space-y-0.5">{doc.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </div>
      )}

      <ErrorNote message={error} />

      <div className="flex gap-1 border-b border-slate-200">
        {(["data", "text", "history"] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium ${tab === t ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
            {t === "data" ? (doc.document_kind === "ledger" ? "Ledger rows" : `Extracted data (${invoices.length})`) : t === "text" ? "Document text" : "History"}
          </button>
        ))}
      </div>

      {tab === "data" && doc.document_kind === "ledger" && <LedgerTable id={doc.id} />}

      {tab === "data" && doc.document_kind !== "ledger" && (
        invoices.length === 0
          ? <Card><Empty>{inFlight ? "Still processing…" : "No invoice was found in this document."}</Empty></Card>
          : invoices.map((inv) => (
              // Re-mount the editor whenever the saved invoice changes, so the form shows fresh values.
              <InvoiceEditor key={`${inv.id}-${inv.corrections.length}-${inv.reviewed}`} invoice={inv} onSaved={load} />
            ))
      )}

      {tab === "text" && (
        <div className="space-y-4">
          {pages.map((p) => (
            <Card key={p.page_index} title={<span>{p.label} <span className="ml-2 text-xs font-normal text-slate-500">{p.method === "ocr" ? `OCR · confidence ${Math.round(p.ocr_confidence ?? 0)}%` : p.method === "pdf_text" ? "digital text" : "spreadsheet"}</span></span>}>
              <pre className="max-h-96 overflow-auto whitespace-pre-wrap font-mono text-xs leading-relaxed text-slate-700">{p.text || "(no text)"}</pre>
            </Card>
          ))}
        </div>
      )}

      {tab === "history" && (
        <Card>
          <ol className="space-y-3">
            {doc.history?.map((e, i) => (
              <li key={i} className="flex gap-4 text-sm">
                <span className="w-44 shrink-0 tabular-nums text-slate-500">{new Date(e.created_at).toLocaleString()}</span>
                <span className="font-medium">{e.event.replace(/_/g, " ")}</span>
                <span className="truncate text-xs text-slate-500">{Object.entries(e.detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</span>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}

function LedgerTable({ id }: { id: string }) {
  const [rows, setRows] = useState<Record<string, string | number | null>[] | null>(null);
  const load = useCallback(async () => setRows((await api.ledger(id)).rows), [id]);
  usePolling(load, null);
  const cols = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"];
  return (
    <Card title={`Ledger spreadsheet · ${rows?.length ?? 0} invoice row(s)`} actions={<Link href="/verify" className="text-xs font-medium text-blue-700 hover:underline">Reconcile against documents →</Link>}>
      <p className="mb-4 text-sm text-slate-600">This spreadsheet is a ledger (one row per invoice). It is used as reference data for PDF-vs-Excel cross-verification, so its rows are not stored as new invoices.</p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500"><tr>{cols.map((c) => <th key={c} className="py-1 pr-4">{FIELD_LABELS[c]}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">
            {rows?.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c} className="py-1.5 pr-4">{r[c] ?? "—"}</td>)}</tr>)}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

const FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"] as const;

function InvoiceEditor({ invoice, onSaved }: { invoice: Invoice; onSaved: () => void }) {
  const initial = () => Object.fromEntries(FIELDS.map((f) => [f, invoice[f] == null ? "" : String(invoice[f])]));
  const [values, setValues] = useState<Record<string, string>>(initial);
  const [lines, setLines] = useState<LineItem[]>(invoice.line_items);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);


  const changed = Object.fromEntries(FIELDS.filter((f) => values[f] !== (invoice[f] == null ? "" : String(invoice[f]))).map((f) => [f, values[f] || null]));
  const linesChanged = JSON.stringify(lines.map(strip)) !== JSON.stringify(invoice.line_items.map(strip));
  const dirty = Object.keys(changed).length > 0 || linesChanged;
  const issuesFor = (f: string) => invoice.issues.filter((i) => i.field === f);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await api.correct(invoice.id, { fields: changed, line_items: linesChanged ? lines.map(strip) : undefined, reason: reason || undefined, corrected_by: "web reviewer" });
      setReason("");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card
      title={<span className="flex items-center gap-3">Invoice {invoice.invoice_number ?? "(no number)"} <StatusBadge status={invoice.validation_status} />{invoice.reviewed && <span className="text-xs font-normal text-emerald-700">✓ approved</span>}</span>}
      actions={<>
        {!invoice.reviewed && <Button variant="secondary" disabled={dirty} onClick={async () => { await api.approve(invoice.id, "web reviewer"); onSaved(); }}>Approve</Button>}
        <Button disabled={!dirty || saving} onClick={save}>{saving ? "Saving…" : "Save corrections"}</Button>
      </>}
    >
      {invoice.issues.length > 0 && (
        <div className="mb-5 space-y-1.5">
          {invoice.issues.map((i, k) => (
            <div key={k} className="flex items-start gap-2 text-sm"><SeverityBadge severity={i.severity} /><span>{i.message}</span></div>
          ))}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {FIELDS.map((f) => (
          <label key={f} className="block">
            <span className="flex items-center justify-between text-xs font-medium text-slate-600">
              {FIELD_LABELS[f]} <Confidence value={invoice.confidence?.[f]} />
            </span>
            <input
              value={values[f]}
              onChange={(e) => setValues({ ...values, [f]: e.target.value })}
              type={f === "invoice_date" ? "date" : "text"}
              inputMode={["subtotal", "tax", "total"].includes(f) ? "decimal" : undefined}
              placeholder="not found"
              className={`mt-1 w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:ring-2 focus:ring-blue-500 ${
                issuesFor(f).some((i) => i.severity === "error") ? "border-red-400 bg-red-50" : issuesFor(f).length ? "border-amber-400 bg-amber-50" : "border-slate-300"}`}
            />
            {invoice.evidence?.[f] && <span className="mt-0.5 block truncate text-[11px] text-slate-500" title={invoice.evidence[f]}>from: “{invoice.evidence[f]}”</span>}
          </label>
        ))}
      </div>

      <h3 className="mt-6 mb-2 text-sm font-semibold">Line items</h3>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th className="py-1 pr-2">Description</th><th className="w-24 pr-2">Qty</th><th className="w-32 pr-2">Unit price</th><th className="w-32 pr-2">Amount</th><th className="w-8" /></tr>
          </thead>
          <tbody>
            {lines.map((li, i) => (
              <tr key={i}>
                {(["description", "quantity", "unit_price", "amount"] as const).map((k) => (
                  <td key={k} className="py-1 pr-2">
                    <input value={li[k] ?? ""} onChange={(e) => {
                      const v = e.target.value;
                      setLines(lines.map((l, j) => j === i ? { ...l, [k]: k === "description" ? v : v === "" ? null : Number(v) } : l));
                    }} className="w-full rounded-md border border-slate-300 px-2 py-1 text-sm" />
                  </td>
                ))}
                <td><button aria-label="Remove line" onClick={() => setLines(lines.filter((_, j) => j !== i))} className="text-slate-400 hover:text-red-600">✕</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <button onClick={() => setLines([...lines, { description: "", quantity: null, unit_price: null, amount: null }])} className="mt-2 text-xs font-medium text-blue-700 hover:underline">+ Add line</button>
        <p className="mt-2 text-right text-sm text-slate-600">Line items total: <span className="font-medium tabular-nums">{money(lines.reduce((s, l) => s + (l.amount ?? 0), 0), invoice.currency)}</span></p>
      </div>

      {dirty && (
        <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for the correction (optional)"
          className="mt-4 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
      )}
      <div className="mt-3"><ErrorNote message={error} /></div>

      {invoice.corrections.length > 0 && (
        <details className="mt-5 text-sm">
          <summary className="cursor-pointer font-medium text-slate-700">Correction history ({invoice.corrections.length})</summary>
          <ul className="mt-2 space-y-1 text-xs text-slate-600">
            {invoice.corrections.map((c, i) => (
              <li key={i}>{new Date(c.created_at).toLocaleString()} · <b>{FIELD_LABELS[c.field] ?? c.field}</b>: {c.old_value ?? "—"} → {c.new_value ?? "—"}{c.reason ? ` (${c.reason})` : ""}</li>
            ))}
          </ul>
        </details>
      )}
      {invoice.extraction_warnings.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer font-medium text-slate-700">AI extraction notes ({invoice.extraction_warnings.length})</summary>
          <ul className="mt-2 list-inside list-disc text-xs text-slate-600">{invoice.extraction_warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </details>
      )}
    </Card>
  );
}

function strip(l: LineItem): LineItem {
  return { description: l.description, quantity: l.quantity, unit_price: l.unit_price, amount: l.amount };
}
