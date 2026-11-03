import { Check, ChevronsUpDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { uid, type User } from "../api";
import { Avatar, Badge, ClassBadge, cn } from "./ui";

export function UserSwitcher({ users, current, onChange }: { users: User[]; current: User | null; onChange: (u: User) => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, []);

  const byTenant = users.reduce<Record<string, User[]>>((acc, u) => ((acc[u.tenant_id] ??= []).push(u), acc), {});

  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-3 rounded-lg py-1.5 pr-2 pl-1.5 text-left ring-1 ring-zinc-200 transition hover:bg-zinc-50 dark:ring-zinc-800 dark:hover:bg-zinc-900">
        {current ? (
          <>
            <Avatar user={current} />
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-sm font-medium">
                {current.user_id}
                <span className="text-xs font-normal text-zinc-400">@{current.tenant_id}</span>
              </div>
              <div className="flex items-center gap-1 text-xs text-zinc-500">{current.roles.join(", ")}</div>
            </div>
            <ClassBadge value={current.clearance} className="ml-1 hidden sm:inline-flex" />
          </>
        ) : <span className="px-2 text-sm text-zinc-500">Select a user…</span>}
        <ChevronsUpDown className="size-4 text-zinc-400" />
      </button>

      {open && (
        <div className="absolute right-0 z-40 mt-2 w-80 animate-fade-in overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-xl dark:border-zinc-800 dark:bg-zinc-900">
          <div className="border-b border-zinc-100 px-3 py-2 text-xs text-zinc-500 dark:border-zinc-800">
            Act as a demo user. Roles &amp; clearance are resolved <b>server-side</b> from their API key.
          </div>
          <div className="max-h-[60vh] overflow-y-auto p-1">
            {Object.entries(byTenant).map(([tenant, us]) => (
              <div key={tenant} className="py-1">
                <div className="px-2 py-1 text-[11px] font-semibold tracking-wider text-zinc-400 uppercase">Tenant · {tenant}</div>
                {us.map((u) => {
                  const active = current && uid(current) === uid(u);
                  return (
                    <button key={uid(u)} onClick={() => { onChange(u); setOpen(false); }}
                      className={cn("flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-zinc-50 dark:hover:bg-zinc-800", active && "bg-indigo-50/60 dark:bg-indigo-500/10")}>
                      <Avatar user={u} size="sm" />
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-medium">{u.user_id}</div>
                        <div className="mt-0.5 flex flex-wrap gap-1">{u.roles.map((r) => <Badge key={r}>{r}</Badge>)}</div>
                      </div>
                      <ClassBadge value={u.clearance} />
                      <Check className={cn("size-4 text-indigo-600", !active && "invisible")} />
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
