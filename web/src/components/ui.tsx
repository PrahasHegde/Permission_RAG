import clsx from "clsx";
import { Loader2, X } from "lucide-react";
import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Classification, User } from "../api";

export const cn = clsx;

const CLASS_STYLES: Record<Classification, string> = {
  public: "bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-400 dark:ring-emerald-500/20",
  internal: "bg-sky-50 text-sky-700 ring-sky-600/20 dark:bg-sky-500/10 dark:text-sky-400 dark:ring-sky-500/20",
  confidential: "bg-amber-50 text-amber-800 ring-amber-600/20 dark:bg-amber-500/10 dark:text-amber-400 dark:ring-amber-500/20",
  restricted: "bg-rose-50 text-rose-700 ring-rose-600/20 dark:bg-rose-500/10 dark:text-rose-400 dark:ring-rose-500/20",
};

const CLASS_DOT: Record<Classification, string> = {
  public: "bg-emerald-500", internal: "bg-sky-500", confidential: "bg-amber-500", restricted: "bg-rose-500",
};

export function ClassBadge({ value, className }: { value: Classification; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[11px] font-medium capitalize ring-1 ring-inset", CLASS_STYLES[value], className)}>
      <span className={cn("size-1.5 rounded-full", CLASS_DOT[value])} />
      {value}
    </span>
  );
}

export function Badge({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "accent" | "success" | "danger" | "warn"; className?: string }) {
  const tones = {
    neutral: "bg-zinc-100 text-zinc-700 ring-zinc-500/15 dark:bg-zinc-800 dark:text-zinc-300 dark:ring-zinc-400/15",
    accent: "bg-brand-50 text-brand-700 ring-brand-600/20 dark:bg-brand-500/10 dark:text-brand-300 dark:ring-brand-400/20",
    success: "bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-400 dark:ring-emerald-500/20",
    danger: "bg-rose-50 text-rose-700 ring-rose-600/20 dark:bg-rose-500/10 dark:text-rose-400 dark:ring-rose-500/20",
    warn: "bg-amber-50 text-amber-800 ring-amber-600/20 dark:bg-amber-500/10 dark:text-amber-400 dark:ring-amber-500/20",
  };
  return <span className={cn("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset whitespace-nowrap", tones[tone], className)}>{children}</span>;
}

export function RoleBadges({ roles }: { roles: string[] }) {
  return <>{roles.map((r) => <Badge key={r}>{r === "*" ? "any role" : r}</Badge>)}</>;
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; loading?: boolean };

export function Button({ variant = "secondary", size = "md", loading, className, children, disabled, ...rest }: BtnProps) {
  const variants = {
    primary: "bg-brand-600 text-white shadow-sm hover:bg-brand-500 focus-visible:outline-brand-600 disabled:bg-brand-600/60",
    secondary: "bg-white text-zinc-800 shadow-sm ring-1 ring-inset ring-zinc-200 hover:bg-zinc-50 dark:bg-zinc-900 dark:text-zinc-100 dark:ring-zinc-800 dark:hover:bg-zinc-800",
    ghost: "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-100",
    danger: "bg-rose-600 text-white hover:bg-rose-500",
  };
  const sizes = { sm: "h-7 px-2.5 text-xs gap-1.5", md: "h-9 px-3.5 text-sm gap-2" };
  return (
    <button
      className={cn("inline-flex items-center justify-center rounded-lg font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-70", variants[variant], sizes[size], className)}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("rounded-xl border border-zinc-200 bg-white shadow-xs dark:border-zinc-800 dark:bg-zinc-900", className)}>{children}</div>;
}

const AVATAR_COLORS = ["bg-indigo-500", "bg-emerald-500", "bg-amber-500", "bg-rose-500", "bg-sky-500", "bg-violet-500", "bg-teal-500", "bg-orange-500"];

export function Avatar({ user, size = "md" }: { user: Pick<User, "user_id" | "tenant_id">; size?: "sm" | "md" | "lg" }) {
  const h = [...`${user.tenant_id}/${user.user_id}`].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
  const sizes = { sm: "size-6 text-[10px]", md: "size-8 text-xs", lg: "size-10 text-sm" };
  return (
    <span className={cn("inline-flex shrink-0 items-center justify-center rounded-full font-semibold uppercase text-white", AVATAR_COLORS[h % AVATAR_COLORS.length], sizes[size])}>
      {user.user_id.slice(0, 2)}
    </span>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-4 animate-spin text-zinc-400", className)} />;
}

export function TypingDots() {
  return (
    <span className="inline-flex items-center gap-1 py-1">
      {[0, 150, 300].map((d) => <span key={d} className="size-1.5 animate-bounce rounded-full bg-zinc-400" style={{ animationDelay: `${d}ms` }} />)}
    </span>
  );
}

export function EmptyState({ icon, title, children, action }: { icon: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
      <div className="mb-4 flex size-12 items-center justify-center rounded-xl bg-zinc-100 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400">{icon}</div>
      <h3 className="text-sm font-semibold">{title}</h3>
      {children && <div className="mt-1 max-w-md text-sm text-zinc-500 dark:text-zinc-400">{children}</div>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export const inputCls =
  "block w-full rounded-lg border-0 bg-white px-3 py-2 text-sm text-zinc-900 shadow-xs ring-1 ring-inset ring-zinc-200 placeholder:text-zinc-400 focus:ring-2 focus:ring-brand-500 focus:outline-none dark:bg-zinc-900 dark:text-zinc-100 dark:ring-zinc-800";

/** A native <dialog>: focus trapping, Escape and inertness of the page behind it come from the browser. */
export function Dialog({ title, onClose, children, side, wide }: { title: ReactNode; onClose: () => void; children: ReactNode; side?: boolean; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} onMouseDown={(e) => { if (e.target === ref.current) ref.current?.close(); }}
      className={cn("border border-zinc-200 bg-white p-0 text-zinc-900 shadow-2xl backdrop:bg-zinc-950/40 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-100",
        side ? "mt-0 mr-0 mb-0 ml-auto h-full max-h-none w-full max-w-2xl animate-slide-in" : cn("m-auto max-h-[90vh] w-[calc(100vw-2rem)] animate-fade-in rounded-2xl", wide ? "max-w-3xl" : "max-w-md"))}>
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between gap-4 border-b border-zinc-100 px-5 py-3.5 dark:border-zinc-800">
          <h2 className="min-w-0 truncate font-semibold">{title}</h2>
          <button type="button" onClick={() => ref.current?.close()} aria-label="Close" className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-600 dark:hover:bg-zinc-800"><X className="size-4" /></button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </dialog>
  );
}

export function Confirm({ title, children, action, busy, onConfirm, onClose }: { title: string; children: ReactNode; action: string; busy?: boolean; onConfirm: () => void; onClose: () => void }) {
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="text-sm text-zinc-600 dark:text-zinc-300">{children}</div>
      <div className="mt-5 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="danger" loading={busy} onClick={onConfirm}>{action}</Button>
      </div>
    </Dialog>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 flex items-baseline justify-between gap-3 text-sm font-medium">{label}{hint && <span className="text-xs font-normal text-zinc-400">{hint}</span>}</span>
      {children}
    </label>
  );
}

/** Shows a secret that can't be retrieved again. */
export function SecretOnce({ value, children }: { value: string; children: ReactNode }) {
  return (
    <div className="space-y-3 text-sm">
      <p>{children}</p>
      <div className="flex gap-2">
        <input readOnly value={value} onFocus={(e) => e.target.select()} aria-label="Secret" className={cn(inputCls, "font-mono")} />
        <Button onClick={() => navigator.clipboard.writeText(value)}>Copy</Button>
      </div>
      <p className="text-xs text-zinc-500">It isn&apos;t stored in readable form, so it can&apos;t be shown again.</p>
    </div>
  );
}

export const splitList = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

export function Skeleton({ rows = 5 }: { rows?: number }) {
  return <div aria-label="Loading" className="space-y-3 p-5">{Array.from({ length: rows }, (_, i) => <div key={i} className="h-5 animate-pulse rounded-md bg-zinc-200/70 dark:bg-zinc-800" style={{ width: `${92 - ((i * 17) % 40)}%` }} />)}</div>;
}

/** Small icon-only button. The label is both the tooltip and the accessible name. */
export function IconButton({ label, active, className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; active?: boolean }) {
  return <button type="button" aria-label={label} title={label} aria-pressed={active} {...rest}
    className={cn("inline-flex size-8 shrink-0 items-center justify-center rounded-lg transition hover:bg-zinc-100 dark:hover:bg-zinc-800", active ? "text-brand-600 dark:text-brand-400" : "text-zinc-500 dark:text-zinc-400", className)} />;
}
