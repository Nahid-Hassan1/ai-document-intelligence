import { Suspense } from "react";
import DocumentView from "@/components/DocumentView";

export default function DocumentPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-500">Loading…</p>}>
      <DocumentView />
    </Suspense>
  );
}
