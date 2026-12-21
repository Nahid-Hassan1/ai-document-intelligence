"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, Card, Empty, ErrorNote, StatusBadge } from "@/components/ui";
import { api, money, type SearchHit } from "@/lib/api";

const MODES = [
  { id: "hybrid", label: "Smart (hybrid)", hint: "Combines keyword and meaning-based search" },
  { id: "keyword", label: "Keyword", hint: "Exact words, numbers and filters" },
  { id: "semantic", label: "Semantic", hint: "Ranks every invoice by closeness of meaning, closest first" },
];

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function run(e?: React.FormEvent) {
    e?.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const params = Object.fromEntries(Object.entries({ q, mode, ...filters }).filter(([, v]) => v));
      setHits(await api.search(params));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  const f = (key: string, label: string, type = "text") => (
    <label className="block">
      <span className="text-xs font-medium text-slate-600">{label}</span>
      <input type={type} value={filters[key] ?? ""} onChange={(e) => setFilters({ ...filters, [key]: e.target.value })}
        className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
    </label>
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Search</h1>
        <p className="mt-1 text-sm text-slate-600">Search every processed invoice by text, meaning or filters.</p>
      </div>

      <form onSubmit={run} className="space-y-4">
        <div className="flex gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. INV-2026-1234, Acme, or “monitors bought last spring”"
            className="flex-1 rounded-lg border border-slate-300 px-4 py-2 text-sm shadow-sm outline-none focus:ring-2 focus:ring-blue-500" />
          <Button type="submit" disabled={loading}>{loading ? "Searching…" : "Search"}</Button>
        </div>
        <div className="flex flex-wrap gap-2">
          {MODES.map((m) => (
            <button type="button" key={m.id} title={m.hint} onClick={() => setMode(m.id)}
              className={`rounded-full px-3 py-1 text-xs font-medium ${mode === m.id ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>{m.label}</button>
          ))}
        </div>
        <details className="rounded-xl border border-slate-200 bg-white p-4">
          <summary className="cursor-pointer text-sm font-medium">Filters</summary>
          <div className="mt-4 grid gap-4 sm:grid-cols-3 lg:grid-cols-5">
            {f("supplier", "Supplier")}
            {f("customer", "Customer")}
            {f("invoice_number", "Invoice number")}
            {f("currency", "Currency (e.g. USD)")}
            <label className="block">
              <span className="text-xs font-medium text-slate-600">Status</span>
              <select value={filters.status ?? ""} onChange={(e) => setFilters({ ...filters, status: e.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
                <option value="">Any</option><option value="valid">Valid</option><option value="needs_review">Needs review</option>
              </select>
            </label>
            {f("date_from", "Date from", "date")}
            {f("date_to", "Date to", "date")}
            {f("min_total", "Min total", "number")}
            {f("max_total", "Max total", "number")}
            {f("file_type", "File type (pdf, xlsx…)")}
          </div>
        </details>
      </form>

      <ErrorNote message={error} />

      {hits && (
        <Card title={`${hits.length} result(s)`}>
          {hits.length === 0 ? <Empty>No invoices match.</Empty> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr><th className="py-2 pr-4">Invoice</th><th className="pr-4">Date</th><th className="pr-4">Supplier</th><th className="pr-4">Customer</th><th className="pr-4 text-right">Total</th><th className="pr-4">Status</th><th className="pr-4">File</th><th className="text-right">Score</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {hits.map((h) => (
                    <tr key={h.invoice.id}>
                      <td className="py-2 pr-4 font-medium"><Link className="hover:underline" href={`/documents/${h.invoice.document_id}`}>{h.invoice.invoice_number ?? "—"}</Link></td>
                      <td className="pr-4 tabular-nums">{h.invoice.invoice_date ?? "—"}</td>
                      <td className="pr-4">{h.invoice.supplier_name ?? "—"}</td>
                      <td className="pr-4">{h.invoice.customer_name ?? "—"}</td>
                      <td className="pr-4 text-right tabular-nums">{money(h.invoice.total, h.invoice.currency)}</td>
                      <td className="pr-4"><StatusBadge status={h.invoice.validation_status} /></td>
                      <td className="pr-4 text-xs text-slate-500">{h.filename}</td>
                      <td className="text-right text-xs tabular-nums text-slate-500">{h.score.toFixed(3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
