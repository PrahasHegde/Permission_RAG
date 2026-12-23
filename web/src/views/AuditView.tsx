import { AlertTriangle, CheckCircle2, Download, Link2, RefreshCw, ScrollText, ShieldAlert, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, uid, type AuditEntry, type User, type VerifyResult } from "../api";
import { useToast } from "../components/toast";
import { Avatar, Badge, Button, Card, ClassBadge, cn, Dialog, EmptyState, inputCls, PageHeader, RoleBadges, Spinner } from "../components/ui";
import { FilterSummary } from "../components/Answer";

const PAGE = 100;
const EVENTS = ["rag.query", "rag.release", "rag.feedback", "doc.read", "doc.upsert", "doc.delete", "auth.login", "auth.login_failed", "auth.demo_login", "auth.logout",
  "auth.password_changed", "apikey.create", "apikey.revoke", "user.create", "user.update", "user.reset_password", "access.request", "access.resolve", "audit.export",
  "auth.sso_login", "conversation.share", "conversation.unshare", "conversation.view_shared", "conversation.delete_all", "doc.lifecycle", "workspace.update", "retention.purge", "account.export"];

/** One line saying what an entry is about. */
const summary = (e: AuditEntry) => e.question ?? e.doc_id ?? [e.target_user, e.topic, e.status, e.name].filter(Boolean).join(" · ");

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

  const [more, setMore] = useState(false);
  const qs = new URLSearchParams({ ...(filterUser ? { user_id: filterUser } : {}), ...(eventType ? { event: eventType } : {}) }).toString();

  const load = useCallback(async (beforeSeq?: number) => {
    setLoading(true);
    try {
      const page = await api<AuditEntry[]>(`/audit?${qs}&limit=${PAGE}${beforeSeq ? `&before_seq=${beforeSeq}` : ""}`);
      setRows((r) => (beforeSeq ? [...(r ?? []), ...page] : page));
      setMore(page.length === PAGE);
      setForbidden(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) { setForbidden(true); setRows(null); }
      else toast("error", "Couldn't load audit log", (e as Error).message);
    } finally { setLoading(false); }
  }, [qs, toast]);

  useEffect(() => { setSelected(null); load(); }, [load]);

  const runVerify = async () => {
    setVerifying(true);
    try { setVerify(await api<VerifyResult>("/audit/verify")); }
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
  const shown = rows ?? [];
  const queries = (rows ?? []).filter((r) => r.event === "rag.query");
  const denied = queries.filter((r) => !r.retrieved?.length).length;
  const blocked = queries.reduce((n, r) => n + (r.blocked_by_postcheck?.length ?? 0), 0);

  return (
    <div className="mx-auto max-w-7xl p-6">
      <PageHeader
        title="Audit log"
        description={<>Append-only and hash-chained. You&apos;re seeing tenant <Badge tone="accent">{user.tenant_id}</Badge> only.</>}
        actions={<>
          <a href={`/audit/export?${qs}`} download><Button size="sm"><Download className="size-3.5" />Export CSV</Button></a>
          <Button size="sm" onClick={() => load()} loading={loading}><RefreshCw className="size-3.5" />Refresh</Button>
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
        <Stat label="Entries loaded" value={rows?.length ?? "–"} />
        <Stat label="Queries" value={queries.length} />
        <Stat label="No authorized context" value={denied} hint="of the loaded entries" />
        <Stat label="Post-check blocks" value={blocked} tone={blocked ? "danger" : "success"} hint={blocked ? "investigate!" : "index filter is sound"} />
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <select className={cn(inputCls, "w-44!")} value={filterUser} onChange={(e) => setFilterUser(e.target.value)}>
            <option value="">All users</option>
            {tenantUsers.map((u) => <option key={u.user_id} value={u.user_id}>{u.user_id}</option>)}
          </select>
          <select className={cn(inputCls, "w-44!")} value={eventType} onChange={(e) => setEventType(e.target.value)}>
            <option value="">All events</option>
            {EVENTS.map((x) => <option key={x}>{x}</option>)}
          </select>
          <span className="ml-auto text-xs text-zinc-400">Click a row for full details</span>
        </div>
        {rows === null ? <div className="flex justify-center p-12"><Spinner className="size-6" /></div>
          : shown.length === 0 ? <EmptyState icon={<ScrollText className="size-5" />} title="No entries">Nothing matches these filters.</EmptyState>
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
                        className={cn("cursor-pointer border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/40", selected?.seq === e.seq && "bg-brand-50/60 dark:bg-brand-500/10")}>
                        <td className="px-4 py-2.5 font-mono text-xs text-zinc-400">{e.seq}</td>
                        <td className="px-4 py-2.5 text-xs whitespace-nowrap text-zinc-500">{new Date(e.ts).toLocaleString()}</td>
                        <td className="px-4 py-2.5"><div className="flex items-center gap-2"><Avatar user={e} size="sm" /><span className="font-medium">{e.user_id}</span></div></td>
                        <td className="max-w-md px-4 py-2.5">
                          <span className="flex items-center gap-2"><Badge tone={e.event.startsWith("rag.") ? "neutral" : "accent"}>{e.event}</Badge><span className="line-clamp-1">{summary(e)}</span></span>
                        </td>
                        <td className="px-4 py-2.5">
                          {e.event === "rag.query" && (docs.length
                            ? <div className="flex flex-wrap gap-1">{docs.map((d) => <ClassBadge key={d.doc_id} value={d.classification} />)}<span className="text-xs text-zinc-400">{docs.length} doc{docs.length > 1 && "s"}</span></div>
                            : <span className="text-xs text-zinc-400">none · model skipped</span>)}
                        </td>
                        <td className="px-4 py-2.5">
                          {(e.blocked_by_postcheck?.length ?? 0) > 0 ? <Badge tone="danger">{e.blocked_by_postcheck!.length} blocked</Badge>
                            : e.status === "error" || e.event === "auth.login_failed" ? <Badge tone="danger">failed</Badge>
                            : e.status === "cancelled" ? <Badge tone="warn">stopped</Badge>
                            : <Badge tone="success">ok</Badge>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {more && <div className="flex justify-center border-t border-zinc-100 p-3 dark:border-zinc-800"><Button size="sm" loading={loading} onClick={() => load(shown[shown.length - 1].seq)}>Load older entries</Button></div>}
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
  const field = (k: string, v: React.ReactNode) => (
    <div className="grid grid-cols-[120px_1fr] gap-3 py-2 text-sm"><dt className="text-zinc-500">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>
  );
  return (
    <Dialog side title={<>#{e.seq} · {e.event}</>} onClose={onClose}>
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
            {!!e.masked && Object.keys(e.masked).length > 0 && field("Hidden from model", Object.entries(e.masked as Record<string, number>).map(([k, n]) => `${n} × ${k}`).join(", "))}
            {e.model && field("Model", `${e.model}${e.llm_provider ? ` · ${e.llm_provider}` : ""}`)}
            {e.latency_ms !== undefined && field("Latency", `${e.latency_ms} ms`)}
            {e.status && field("Status", e.error ? <span className="text-rose-600">{e.error}</span> : <Badge tone={e.status === "ok" ? "success" : "neutral"}>{e.status}</Badge>)}
            {e.event === "doc.upsert" && field("Document", <span className="flex flex-wrap items-center gap-1.5"><span className="font-mono">{e.doc_id}</span>{e.classification && <ClassBadge value={e.classification} />}<RoleBadges roles={e.allowed_roles ?? []} />{(e.allowed_users ?? []).map((u) => <Badge key={u} tone="accent">user: {u}</Badge>)}</span>)}
            {e.answer_sha256 && field("Answer hash", <span className="font-mono text-xs">{e.answer_sha256}</span>)}
            {field("Request ID", <span className="font-mono text-xs">{e.request_id}</span>)}
            {field("Entry hash", <span className="font-mono text-xs">{e.hash}</span>)}
          </dl>
          <details className="mt-4">
            <summary className="cursor-pointer text-xs font-medium text-zinc-500">Raw JSON</summary>
            <pre className="mt-2 overflow-x-auto rounded-lg bg-zinc-950 p-3 font-mono text-[11px] text-zinc-300">{JSON.stringify(e, null, 2)}</pre>
          </details>
    </Dialog>
  );
}
