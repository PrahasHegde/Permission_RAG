import { AlertTriangle, CheckCircle2, Link2, RefreshCw, ScrollText, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, uid, type AuditEntry, type User, type VerifyResult } from "../api";
import { useToast } from "../components/toast";
import { Avatar, Badge, Button, Card, ClassBadge, cn, EmptyState, inputCls, PageHeader, RoleBadges, Spinner } from "../components/ui";
import { FilterSummary } from "./ChatView";

export function AuditView({ user, users, onSwitch }: { user: User; users: User[]; onSwitch: (u: User) => void }) {
  const toast = useToast();
  const [rows, setRows] = useState<AuditEntry[] | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [filterUser, setFilterUser] = useState("");
  const [eventType, setEventType] = useState("");
  const [verify, setVerify] = useState<VerifyResult | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [selected, setSelected] = useState<AuditEntry | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams({ limit: "300", ...(filterUser ? { user_id: filterUser } : {}) });
      setRows(await api<AuditEntry[]>(`/audit?${qs}`, { apiKey: user.api_key }));
      setForbidden(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) { setForbidden(true); setRows(null); }
      else toast("error", "Couldn't load audit log", (e as Error).message);
    } finally { setLoading(false); }
  }, [user, filterUser, toast]);

  useEffect(() => { setVerify(null); setSelected(null); load(); }, [load]);
  useEffect(() => { setFilterUser(""); }, [user]);

  const runVerify = async () => {
    setVerifying(true);
    try { setVerify(await api<VerifyResult>("/audit/verify", { apiKey: user.api_key })); }
    catch (e) { toast("error", "Verify failed", (e as Error).message); }
    finally { setVerifying(false); }
  };

  if (forbidden) {
    const auditors = users.filter((u) => u.roles.includes("auditor"));
    return (
      <div className="mx-auto max-w-2xl p-6 pt-16">
        <Card>
          <EmptyState icon={<ShieldAlert className="size-5 text-rose-500" />} title="403 Forbidden: auditor role required"
            action={<div className="flex flex-wrap justify-center gap-2">{auditors.map((a) => (
              <Button key={uid(a)} onClick={() => onSwitch(a)}><Avatar user={a} size="sm" />Act as {a.user_id} <span className="text-zinc-400">@{a.tenant_id}</span></Button>
            ))}</div>}>
            <b>{user.user_id}</b> ({user.roles.join(", ")}) can&apos;t read the audit log. The <b>server</b> refused the request, not just the UI.
            Auditors only ever see their own tenant&apos;s entries.
          </EmptyState>
        </Card>
      </div>
    );
  }

  const tenantUsers = users.filter((u) => u.tenant_id === user.tenant_id);
  const shown = (rows ?? []).filter((r) => !eventType || r.event === eventType);
  const queries = (rows ?? []).filter((r) => r.event === "rag.query");
  const denied = queries.filter((r) => !r.retrieved?.length).length;
  const blocked = queries.reduce((n, r) => n + (r.blocked_by_postcheck?.length ?? 0), 0);

  return (
    <div className="mx-auto max-w-7xl p-6">
      <PageHeader
        title="Audit log"
        description={<>Append-only and hash-chained. You&apos;re seeing tenant <Badge tone="accent">{user.tenant_id}</Badge> only.</>}
        actions={<>
          <Button size="sm" onClick={load} loading={loading}><RefreshCw className="size-3.5" />Refresh</Button>
          <Button size="sm" variant="primary" onClick={runVerify} loading={verifying}><Link2 className="size-3.5" />Verify hash chain</Button>
        </>}
      />

      {verify && (
        <div className={cn("mb-4 flex animate-fade-in items-start gap-3 rounded-xl border p-4",
          verify.ok ? "border-emerald-200 bg-emerald-50 dark:border-emerald-900 dark:bg-emerald-950/30" : "border-rose-200 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/30")}>
          {verify.ok ? <ShieldCheck className="size-5 text-emerald-600" /> : <AlertTriangle className="size-5 text-rose-600" />}
          <div className="min-w-0 text-sm">
            <p className="font-medium">{verify.ok ? `Chain intact: ${verify.entries_checked} entries verified` : `Tampering detected at entry #${verify.bad_seq}`}</p>
            <p className="mt-0.5 font-mono text-xs break-all text-zinc-500">{verify.ok ? `head ${verify.head_hash}` : verify.problem}</p>
          </div>
        </div>
      )}

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Entries (filtered)" value={rows?.length ?? "–"} />
        <Stat label="Queries" value={queries.length} />
        <Stat label="No authorized context" value={denied} hint="model not called" />
        <Stat label="Post-check blocks" value={blocked} tone={blocked ? "danger" : "success"} hint={blocked ? "investigate!" : "index filter is sound"} />
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <select className={cn(inputCls, "w-44")} value={filterUser} onChange={(e) => setFilterUser(e.target.value)}>
            <option value="">All users</option>
            {tenantUsers.map((u) => <option key={u.user_id} value={u.user_id}>{u.user_id}</option>)}
          </select>
          <select className={cn(inputCls, "w-44")} value={eventType} onChange={(e) => setEventType(e.target.value)}>
            <option value="">All events</option>
            <option value="rag.query">rag.query</option>
            <option value="doc.upsert">doc.upsert</option>
          </select>
          <span className="ml-auto text-xs text-zinc-400">Click a row for full details</span>
        </div>
        {rows === null ? <div className="flex justify-center p-12"><Spinner className="size-6" /></div>
          : shown.length === 0 ? <EmptyState icon={<ScrollText className="size-5" />} title="No entries yet">Ask something in Chat and it will appear here.</EmptyState>
          : (
            <div className="max-h-[calc(100vh-420px)] min-h-64 overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 z-10 bg-zinc-50 text-xs text-zinc-500 dark:bg-zinc-900">
                  <tr>{["#", "Time", "User", "Event / question", "Retrieved → model", "Status"].map((h) => <th key={h} className="px-4 py-2.5 text-left font-semibold">{h}</th>)}</tr>
                </thead>
                <tbody>
                  {shown.map((e) => {
                    const docs = [...new Map((e.retrieved ?? []).map((r) => [r.doc_id, r])).values()];
                    return (
                      <tr key={e.seq} onClick={() => setSelected(e)}
                        className={cn("cursor-pointer border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/40", selected?.seq === e.seq && "bg-indigo-50/60 dark:bg-indigo-500/10")}>
                        <td className="px-4 py-2.5 font-mono text-xs text-zinc-400">{e.seq}</td>
                        <td className="px-4 py-2.5 text-xs whitespace-nowrap text-zinc-500">{new Date(e.ts).toLocaleString()}</td>
                        <td className="px-4 py-2.5"><div className="flex items-center gap-2"><Avatar user={e} size="sm" /><span className="font-medium">{e.user_id}</span></div></td>
                        <td className="max-w-md px-4 py-2.5">
                          {e.event === "doc.upsert"
                            ? <span className="flex items-center gap-2"><Badge tone="accent">indexed</Badge><span className="font-mono text-xs">{e.doc_id}</span>{e.classification && <ClassBadge value={e.classification} />}</span>
                            : <span className="line-clamp-1">{e.question}</span>}
                        </td>
                        <td className="px-4 py-2.5">
                          {e.event === "rag.query" && (docs.length
                            ? <div className="flex flex-wrap gap-1">{docs.map((d) => <ClassBadge key={d.doc_id} value={d.classification} />)}<span className="text-xs text-zinc-400">{docs.length} doc{docs.length > 1 && "s"}</span></div>
                            : <span className="text-xs text-zinc-400">none · model skipped</span>)}
                        </td>
                        <td className="px-4 py-2.5">
                          {(e.blocked_by_postcheck?.length ?? 0) > 0 ? <Badge tone="danger">{e.blocked_by_postcheck!.length} blocked</Badge>
                            : e.status === "error" ? <Badge tone="danger">error</Badge>
                            : <Badge tone="success">ok</Badge>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
      </Card>

      {selected && <Drawer entry={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function Stat({ label, value, hint, tone }: { label: string; value: number | string; hint?: string; tone?: "danger" | "success" }) {
  return (
    <Card className="p-4">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className={cn("mt-1 text-2xl font-semibold tabular-nums", tone === "danger" && "text-rose-600", tone === "success" && "text-emerald-600")}>{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-zinc-400">{hint}</div>}
    </Card>
  );
}

function Drawer({ entry: e, onClose }: { entry: AuditEntry; onClose: () => void }) {
  useEffect(() => {
    const esc = (ev: KeyboardEvent) => ev.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  const field = (k: string, v: React.ReactNode) => (
    <div className="grid grid-cols-[120px_1fr] gap-3 py-2 text-sm"><dt className="text-zinc-500">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>
  );
  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div className="absolute inset-0 animate-fade-in bg-zinc-950/30 backdrop-blur-[1px]" onClick={onClose} />
      <div className="relative flex h-full w-full max-w-xl animate-slide-in flex-col bg-white shadow-2xl dark:bg-zinc-900">
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4 dark:border-zinc-800">
          <div>
            <div className="text-xs text-zinc-500">Audit entry #{e.seq}</div>
            <div className="font-semibold">{e.event}</div>
          </div>
          <button onClick={onClose} className="rounded-lg p-2 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800"><X className="size-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">
          <dl className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {field("Time", new Date(e.ts).toLocaleString())}
            {field("User", <span className="flex flex-wrap items-center gap-1.5"><b>{e.user_id}</b><Badge tone="accent">{e.tenant_id}</Badge>{e.roles && <RoleBadges roles={e.roles} />}{e.clearance && <ClassBadge value={e.clearance} />}</span>)}
            {e.question && field("Question", e.question)}
            {e.filter && field("Pre-filter", <FilterSummary f={e.filter} />)}
            {e.event === "rag.query" && field("Sent to model", e.retrieved?.length ? (
              <ul className="space-y-1">{e.retrieved.map((r) => <li key={r.chunk_id} className="flex items-center gap-2"><ClassBadge value={r.classification} /><span className="font-mono text-xs">{r.chunk_id}</span><span className="text-xs text-zinc-400">d={r.distance}</span></li>)}</ul>
            ) : <span className="text-zinc-400">nothing (model not called)</span>)}
            {e.event === "rag.query" && field("Post-check", (e.blocked_by_postcheck?.length ?? 0) > 0
              ? <span className="text-rose-600">{e.blocked_by_postcheck!.join(", ")}</span> : <span className="flex items-center gap-1 text-emerald-600"><CheckCircle2 className="size-4" />nothing blocked</span>)}
            {e.model && field("Model", `${e.model}${e.llm_provider ? ` · ${e.llm_provider}` : ""}`)}
            {e.latency_ms !== undefined && field("Latency", `${e.latency_ms} ms`)}
            {e.status && field("Status", e.status === "ok" ? <Badge tone="success">ok</Badge> : <span className="text-rose-600">{e.error}</span>)}
            {e.event === "doc.upsert" && field("Document", <span className="flex flex-wrap items-center gap-1.5"><span className="font-mono">{e.doc_id}</span>{e.classification && <ClassBadge value={e.classification} />}<RoleBadges roles={e.allowed_roles ?? []} />{(e.allowed_users ?? []).map((u) => <Badge key={u} tone="accent">user: {u}</Badge>)}</span>)}
            {e.answer_sha256 && field("Answer hash", <span className="font-mono text-xs">{e.answer_sha256}</span>)}
            {field("Request ID", <span className="font-mono text-xs">{e.request_id}</span>)}
            {field("Entry hash", <span className="font-mono text-xs">{e.hash}</span>)}
          </dl>
          <details className="mt-4">
            <summary className="cursor-pointer text-xs font-medium text-zinc-500">Raw JSON</summary>
            <pre className="mt-2 overflow-x-auto rounded-lg bg-zinc-950 p-3 font-mono text-[11px] text-zinc-300">{JSON.stringify(e, null, 2)}</pre>
          </details>
        </div>
      </div>
    </div>
  );
}
