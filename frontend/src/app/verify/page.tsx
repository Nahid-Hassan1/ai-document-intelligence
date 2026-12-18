"use client";

import { useEffect, useMemo, useState } from "react";
import { Button, Card, Empty, ErrorNote } from "@/components/ui";
import { api, FIELD_LABELS, type Comparison, type Doc, type Invoice, type Reconciliation } from "@/lib/api";

type InvoiceOption = { id: string; label: string };

export default function VerifyPage() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [options, setOptions] = useState<InvoiceOption[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const all = (await api.documents({ limit: "200" })).filter((d) => d.status === "completed" || d.status === "needs_review");
        setDocs(all);
        const results = await Promise.all(all.filter((d) => d.invoice_count > 0).map((d) => api.results(d.id)));
        setOptions(results.flatMap((r) => r.invoices.map((i: Invoice) => ({ id: i.id, label: `${r.document.filename} — ${i.invoice_number ?? "(no number)"}` }))));
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    })();
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Cross-verification</h1>
        <p className="mt-1 text-sm text-slate-600">Compare two documents of the same invoice, or check documents against an Excel/CSV ledger.</p>
      </div>
      <ErrorNote message={error} />
      <CompareCard options={options} />
      <ReconcileCard docs={docs} />
    </div>
  );
}

function CompareCard({ options }: { options: InvoiceOption[] }) {
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [result, setResult] = useState<Comparison | null>(null);
  const [error, setError] = useState<string | null>(null);

  const select = (value: string, set: (v: string) => void, label: string) => (
    <label className="block flex-1">
      <span className="text-xs font-medium text-slate-600">{label}</span>
      <select value={value} onChange={(e) => set(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
        <option value="">Choose an invoice…</option>
        {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
      </select>
    </label>
  );

  return (
    <Card title="Document vs document (e.g. PDF vs PDF)">
      <div className="flex flex-wrap items-end gap-4">
        {select(left, setLeft, "First document")}
        {select(right, setRight, "Second document")}
        <Button disabled={!left || !right || left === right} onClick={async () => {
          setError(null);
          try { setResult(await api.compare(left, right)); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
        }}>Compare</Button>
      </div>
      <div className="mt-3"><ErrorNote message={error} /></div>
      {result && <ComparisonView c={result} />}
    </Card>
  );
}

function ComparisonView({ c }: { c: Comparison }) {
  return (
    <div className="mt-5">
      <p className={`mb-3 text-sm font-semibold ${c.status === "match" ? "text-emerald-700" : "text-red-700"}`}>
        {c.status === "match" ? "✓ The documents match." : `✗ ${c.fields.filter((f) => f.status !== "match").length} field difference(s), ${c.line_item_diffs.length} line difference(s).`}
      </p>
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
          <tr><th className="py-1 pr-4">Field</th><th className="pr-4">{c.left_label}</th><th className="pr-4">{c.right_label}</th><th>Result</th></tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {c.fields.map((f) => (
            <tr key={f.field} className={f.status === "match" ? "" : "bg-red-50"}>
              <td className="py-1.5 pr-4 font-medium">{FIELD_LABELS[f.field] ?? f.field}</td>
              <td className="pr-4">{f.left ?? "—"}</td>
              <td className="pr-4">{f.right ?? "—"}</td>
              <td className="text-xs">{f.status === "match" ? "✓" : `${f.status.replace("_", " ")}${f.note ? ` (${f.note})` : ""}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {c.line_item_diffs.length > 0 && (
        <ul className="mt-3 list-inside list-disc text-sm text-red-700">{c.line_item_diffs.map((d, i) => <li key={i}>{d}</li>)}</ul>
      )}
    </div>
  );
}

function ReconcileCard({ docs }: { docs: Doc[] }) {
  const sheets = useMemo(() => docs.filter((d) => d.document_kind === "ledger"), [docs]);
  const others = useMemo(() => docs.filter((d) => d.invoice_count > 0), [docs]);
  const [ledger, setLedger] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [result, setResult] = useState<Reconciliation | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <Card title="Documents vs spreadsheet ledger (e.g. PDF vs Excel)">
      <div className="grid gap-5 md:grid-cols-2">
        <label className="block">
          <span className="text-xs font-medium text-slate-600">Ledger spreadsheet (one row per invoice)</span>
          <select value={ledger} onChange={(e) => setLedger(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
            <option value="">{sheets.length ? "Choose a spreadsheet…" : "Upload a ledger spreadsheet first"}</option>
            {sheets.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}
          </select>
        </label>
        <div>
          <span className="text-xs font-medium text-slate-600">Documents to check ({chosen.length} selected)</span>
          <div className="mt-1 max-h-40 space-y-1 overflow-auto rounded-lg border border-slate-300 p-2 text-sm">
            {others.length === 0 ? <Empty>No processed documents yet.</Empty> : others.filter((d) => d.id !== ledger).map((d) => (
              <label key={d.id} className="flex items-center gap-2">
                <input type="checkbox" checked={chosen.includes(d.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, d.id] : chosen.filter((x) => x !== d.id))} />
                {d.filename}
              </label>
            ))}
          </div>
        </div>
      </div>
      <Button className="mt-4" disabled={!ledger || chosen.length === 0} onClick={async () => {
        setError(null);
        try { setResult(await api.reconcile(chosen, ledger)); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
      }}>Reconcile</Button>
      <div className="mt-3"><ErrorNote message={error} /></div>

      {result && (
        <div className="mt-5 space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              ["Matched", result.summary.matched_ok, "text-emerald-700"],
              ["Differences", result.summary.matched_with_differences, "text-red-700"],
              ["Missing in ledger", result.summary.missing_in_ledger, "text-amber-700"],
              ["Missing in documents", result.summary.missing_in_documents, "text-amber-700"],
            ].map(([label, n, color]) => (
              <div key={label as string} className="rounded-lg border border-slate-200 p-3">
                <div className={`text-2xl font-semibold tabular-nums ${color}`}>{n}</div>
                <div className="text-xs text-slate-600">{label}</div>
              </div>
            ))}
          </div>
          {result.matched.filter((m) => m.status === "mismatch").map((m, i) => (
            <div key={i} className="rounded-lg border border-red-200 p-4">
              <p className="mb-1 text-sm font-semibold">Invoice {m.invoice_number}</p>
              <ComparisonView c={{ ...m, fields: m.fields.filter((f) => f.status !== "match") }} />
            </div>
          ))}
          {result.missing_in_ledger.length > 0 && <p className="text-sm"><b>Not in the ledger:</b> {result.missing_in_ledger.join(", ")}</p>}
          {result.missing_in_documents.length > 0 && <p className="text-sm"><b>In the ledger but no document:</b> {result.missing_in_documents.join(", ")}</p>}
        </div>
      )}
    </Card>
  );
}
