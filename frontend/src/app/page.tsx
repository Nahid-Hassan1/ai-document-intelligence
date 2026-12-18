"use client";

import Link from "next/link";
import { useCallback, useRef, useState } from "react";
import { Button, Card, Empty, ErrorNote, Progress, StatusBadge } from "@/components/ui";
import { usePolling } from "@/lib/usePolling";
import { api, bytes, type Doc, type UploadResponse } from "@/lib/api";

const ACCEPT = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";
const FILTERS = ["all", "processing", "completed", "needs_review", "failed"] as const;

export default function DocumentsPage() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [lastUpload, setLastUpload] = useState<UploadResponse | null>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      setDocs(await api.documents({ limit: "200" }));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  // Poll while anything is still in flight, so progress updates live.
  const busy = docs.some((d) => d.status === "queued" || d.status === "processing");
  usePolling(load, busy ? 1500 : 8000);

  async function upload(files: File[]) {
    if (!files.length) return;
    setUploading(true);
    try {
      setLastUpload(await api.upload(files));
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
      if (input.current) input.current.value = "";
    }
  }

  const shown = docs.filter((d) =>
    filter === "all" ? true : filter === "processing" ? d.status === "queued" || d.status === "processing" : d.status === filter,
  );
  const count = (s: string) => docs.filter((d) => (s === "processing" ? d.status === "queued" || d.status === "processing" : d.status === s)).length;
  const failed = count("failed");

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Documents</h1>
        <p className="mt-1 text-sm text-slate-600">Upload invoices in any format. Text is read with OCR where needed, fields are extracted by AI and checked automatically.</p>
      </div>

      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); upload(Array.from(e.dataTransfer.files)); }}
        className={`rounded-xl border-2 border-dashed px-6 py-10 text-center transition ${dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-white"}`}
      >
        <p className="text-sm font-medium text-slate-800">Drag and drop files here</p>
        <p className="mt-1 text-xs text-slate-500">PDF, JPG, PNG, TIFF, XLSX, XLS, CSV · several files at once</p>
        <Button className="mt-4" onClick={() => input.current?.click()} disabled={uploading}>
          {uploading ? "Uploading…" : "Choose files"}
        </Button>
        <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => upload(Array.from(e.target.files ?? []))} />
      </div>

      {lastUpload && (
        <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm">
          <span className="font-medium">{lastUpload.accepted} file(s) queued</span>
          {lastUpload.rejected > 0 && <span className="text-red-700"> · {lastUpload.rejected} rejected</span>}
          <ul className="mt-1 space-y-0.5 text-xs text-slate-600">
            {lastUpload.items.filter((i) => !i.accepted || i.identical_to || i.error).map((i, k) => (
              <li key={k} className={i.accepted ? "text-amber-700" : "text-red-700"}>
                {i.error ?? `${i.filename}: identical to a file uploaded earlier`}
              </li>
            ))}
          </ul>
        </div>
      )}

      <ErrorNote message={error} />

      <Card
        title="Processing queue"
        actions={failed > 0 && (
          <Button variant="secondary" onClick={async () => { await api.reprocessFailed(); load(); }}>
            Retry {failed} failed
          </Button>
        )}
      >
        <div className="mb-4 flex flex-wrap gap-2">
          {FILTERS.map((f) => (
            <button key={f} onClick={() => setFilter(f)}
              className={`rounded-full px-3 py-1 text-xs font-medium ${filter === f ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>
              {f === "all" ? `All (${docs.length})` : `${f.replace("_", " ")} (${count(f)})`}
            </button>
          ))}
        </div>
        {shown.length === 0 ? (
          <Empty>No documents yet. Upload some files to get started.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr><th className="py-2 pr-4">File</th><th className="pr-4">Status</th><th className="w-56 pr-4">Progress</th><th className="pr-4">Pages</th><th className="pr-4">Invoices</th><th className="pr-4">Time</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shown.map((d) => (
                  <tr key={d.id} className="align-middle">
                    <td className="py-3 pr-4">
                      <Link href={`/documents/${d.id}`} className="font-medium text-slate-900 hover:underline">{d.filename}</Link>
                      <div className="text-xs text-slate-500">{d.file_type?.toUpperCase() ?? "—"} · {bytes(d.size_bytes)}{d.used_ocr ? " · OCR" : ""}{d.document_kind === "ledger" ? " · ledger" : ""}</div>
                    </td>
                    <td className="pr-4"><StatusBadge status={d.status} /></td>
                    <td className="pr-4">
                      <Progress value={d.progress} failed={d.status === "failed"} />
                      <div className="mt-1 text-xs text-slate-500">
                        {d.status === "failed" ? <span className="text-red-700">{d.error_message}</span> : d.stage}
                      </div>
                    </td>
                    <td className="pr-4 tabular-nums">{d.page_count ?? "—"}</td>
                    <td className="pr-4 tabular-nums">{d.invoice_count}</td>
                    <td className="pr-4 tabular-nums text-slate-600">{d.timings_ms?.total != null ? `${(d.timings_ms.total / 1000).toFixed(1)} s` : "—"}</td>
                    <td className="text-right"><Link href={`/documents/${d.id}`} className="text-xs font-medium text-blue-700 hover:underline">Open →</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
