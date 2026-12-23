import { Check, Minus, RefreshCw } from "lucide-react";
import { Fragment } from "react";
import { uid, type Matrix, type User } from "../api";
import { Avatar, Badge, Button, Card, ClassBadge, cn, PageHeader, Spinner } from "../components/ui";

export function MatrixView({ matrix, current, onSelectUser, onRefresh }: { matrix: Matrix | null; current: User; onSelectUser?: (u: User) => void; onRefresh: () => void }) {
  if (!matrix) return <div className="flex justify-center p-20"><Spinner className="size-6" /></div>;
  const { users, documents } = matrix;
  const tenants = [...new Set(documents.map((d) => d.tenant_id))];

  return (
    <div className="mx-auto max-w-7xl p-6">
      <PageHeader
        title="Access matrix"
        description={<>Computed by <code className="rounded bg-zinc-100 px-1 font-mono text-xs dark:bg-zinc-800">can_access()</code>, the same policy the post-check uses. {onSelectUser ? " Click a user to act as them." : " Documents above your clearance aren't listed."}</>}
        actions={<Button size="sm" onClick={onRefresh}><RefreshCw className="size-3.5" />Refresh</Button>}
      />
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-zinc-200 bg-zinc-50/80 dark:border-zinc-800 dark:bg-zinc-900">
                <th className="sticky left-0 z-10 min-w-64 bg-zinc-50 px-4 py-3 text-left text-xs font-semibold text-zinc-500 dark:bg-zinc-900">Document</th>
                <th className="px-3 py-3 text-left text-xs font-semibold text-zinc-500">Granted to</th>
                {users.map((u) => {
                  const active = uid(u) === uid(current);
                  return (
                    <th key={uid(u)} className="px-2 py-2">
                      <button disabled={!onSelectUser} onClick={() => onSelectUser?.(u)}
                        className={cn("mx-auto flex flex-col items-center gap-1 rounded-lg px-2 py-1.5 transition hover:bg-white dark:hover:bg-zinc-800", active && "bg-brand-50 ring-1 ring-brand-200 dark:bg-brand-500/10 dark:ring-brand-500/30")}>
                        <Avatar user={u} size="sm" />
                        <span className="text-xs font-medium">{u.user_id}</span>
                        <ClassBadge value={u.clearance} />
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {tenants.map((t) => (
                <Fragment key={t}>
                  <tr className="bg-brand-50/40 dark:bg-brand-500/5">
                    <td colSpan={2 + users.length} className="px-4 py-1.5 text-[11px] font-semibold tracking-wider text-brand-600 uppercase dark:text-brand-400">Tenant · {t}</td>
                  </tr>
                  {documents.filter((d) => d.tenant_id === t).map((d) => (
                    <tr key={d.doc_id} className="group border-b border-zinc-100 last:border-0 hover:bg-zinc-50/60 dark:border-zinc-800/70 dark:hover:bg-zinc-800/30">
                      <td className="sticky left-0 bg-white px-4 py-3 group-hover:bg-zinc-50 dark:bg-zinc-900 dark:group-hover:bg-zinc-800/60">
                        <div className="flex items-center gap-2"><span className="font-medium">{d.title}</span><ClassBadge value={d.classification} /></div>
                        <div className="mt-0.5 font-mono text-[11px] text-zinc-400">{d.doc_id} · {d.chunks} chunk{d.chunks !== 1 && "s"}</div>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-wrap gap-1">
                          {d.allowed_roles.map((r) => <Badge key={r}>{r === "*" ? "any role" : r}</Badge>)}
                          {d.allowed_users.map((x) => <Badge key={x} tone="accent">user: {x}</Badge>)}
                        </div>
                      </td>
                      {users.map((u) => {
                        const ok = d.access[uid(u)];
                        const active = uid(u) === uid(current);
                        return (
                          <td key={uid(u)} className={cn("px-2 py-3 text-center", active && "bg-brand-50/40 dark:bg-brand-500/5")}>
                            {ok ? (
                              <span className="inline-flex size-6 items-center justify-center rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-400" title={`${u.user_id}: ${d.reasons[uid(u)]}`}>
                                <Check className="size-3.5" strokeWidth={3} />
                              </span>
                            ) : (
                              <span className="inline-flex size-6 items-center justify-center text-zinc-300 dark:text-zinc-700" title={`${u.user_id}: ${d.reasons[uid(u)]}`}><Minus className="size-3.5" /></span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-xs text-zinc-500">
        <span>Rule: same tenant <b>and</b> clearance ≥ classification <b>and</b> (role match <b>or</b> explicit user grant). Hover a cell for the reason.</span>
      </div>
    </div>
  );
}
