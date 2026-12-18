import type { ReactNode } from "react";
import type { DocStatus } from "@/lib/api";

const STATUS_STYLE: Record<string, string> = {
  queued: "bg-slate-100 text-slate-700 ring-slate-300",
  processing: "bg-blue-50 text-blue-700 ring-blue-300",
  completed: "bg-emerald-50 text-emerald-700 ring-emerald-300",
  valid: "bg-emerald-50 text-emerald-700 ring-emerald-300",
  needs_review: "bg-amber-50 text-amber-800 ring-amber-300",
  failed: "bg-red-50 text-red-700 ring-red-300",
};

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  processing: "Processing",
  completed: "Completed",
  valid: "Valid",
  needs_review: "Needs review",
  failed: "Failed",
};

export function StatusBadge({ status }: { status: DocStatus | "valid" | string }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${STATUS_STYLE[status] ?? STATUS_STYLE.queued}`}>
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const style =
    severity === "error" ? "bg-red-100 text-red-800" : severity === "warning" ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-700";
  return <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${style}`}>{severity}</span>;
}

export function Progress({ value, failed }: { value: number; failed?: boolean }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-full rounded-full transition-all duration-500 ${failed ? "bg-red-500" : value >= 100 ? "bg-emerald-500" : "bg-blue-500"}`} style={{ width: `${value}%` }} />
    </div>
  );
}

export function Confidence({ value }: { value: number | undefined }) {
  if (value === undefined) return null;
  const pct = Math.round(value * 100);
  const color = pct >= 85 ? "text-emerald-700" : pct >= 60 ? "text-amber-700" : "text-red-700";
  return <span className={`text-xs tabular-nums ${color}`} title="AI confidence">{pct}%</span>;
}

export function Card({ title, actions, children, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-4 border-b border-slate-100 px-5 py-3">
          <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function Button({
  children, variant = "primary", ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" }) {
  const styles = {
    primary: "bg-slate-900 text-white hover:bg-slate-700",
    secondary: "bg-white text-slate-800 ring-1 ring-inset ring-slate-300 hover:bg-slate-50",
    danger: "bg-white text-red-700 ring-1 ring-inset ring-red-300 hover:bg-red-50",
  }[variant];
  return (
    <button {...props} className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${props.className ?? ""}`}>
      {children}
    </button>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{message}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-8 text-center text-sm text-slate-500">{children}</p>;
}
