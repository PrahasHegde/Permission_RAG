import { CheckCircle2, Lock, Play, XCircle } from "lucide-react";
import { useState } from "react";
import { api, uid, type Health, type QueryResponse, type User } from "../api";
import { Markdown, type Cites } from "../components/Markdown";
import { Avatar, Button, Card, ClassBadge, cn, inputCls, PageHeader, RoleBadges, TypingDots } from "../components/ui";

type Result = { state: "queued" | "running" } | { state: "done"; r: QueryResponse } | { state: "error"; error: string };

const cites = (r: QueryResponse): Cites => new Map([...new Map(r.sources.map((s) => [s.doc_id, s.title]))].map(([id, title], i) => [id, { n: i + 1, title }]));

const PRESETS = [
  "What are the salary bands for senior engineers?",
  "What was Q3 revenue and are we acquiring anyone?",
  "What is Project Falcon?",
  "How many PTO days do I get?",
];

export function CompareView({ users, health }: { users: User[]; health: Health | null }) {
  const [q, setQ] = useState(PRESETS[0]);
  const [tenant, setTenant] = useState("");
  const [results, setResults] = useState<Record<string, Result>>({});
  const [running, setRunning] = useState(false);
  const tenants = [...new Set(users.map((u) => u.tenant_id))];
  const pool = users.filter((u) => !tenant || u.tenant_id === tenant);

  const run = async () => {
    if (!q.trim()) return;
    setRunning(true);
    setResults(Object.fromEntries(pool.map((u) => [uid(u), { state: "queued" } as Result])));
    // Hosted APIs handle parallel calls; a local GPU serves one generation at a time.
    const concurrency = health?.llm.hosted ? 3 : 1;
    const queue = [...pool];
    const worker = async () => {
      for (let u = queue.shift(); u; u = queue.shift()) {
        const key = uid(u);
        setResults((r) => ({ ...r, [key]: { state: "running" } }));
        try {
          const r = await api<QueryResponse>("/query", { method: "POST", body: { question: q.trim() }, apiKey: u.api_key });
          setResults((x) => ({ ...x, [key]: { state: "done", r } }));
        } catch (e) {
          setResults((x) => ({ ...x, [key]: { state: "error", error: (e as Error).message } }));
        }
      }
    };
    await Promise.all(Array.from({ length: concurrency }, worker));
    setRunning(false);
  };

  const done = Object.values(results).filter((r) => r.state === "done") as { state: "done"; r: QueryResponse }[];
  const answered = done.filter((d) => d.r.sources.length > 0).length;

  return (
    <div className="mx-auto max-w-7xl p-6">
      <PageHeader title="Compare users" description="One question, asked by every user. Each user's answer is built only from what that user may read." />

      <Card className="mb-6 p-4">
        <form className="flex flex-col gap-3 md:flex-row" onSubmit={(e) => { e.preventDefault(); run(); }}>
          <input className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a question…" />
          <select className={cn(inputCls, "md:w-44")} value={tenant} onChange={(e) => setTenant(e.target.value)}>
            <option value="">All tenants</option>
            {tenants.map((t) => <option key={t} value={t}>Tenant: {t}</option>)}
          </select>
          <Button variant="primary" loading={running} className="shrink-0"><Play className="size-4" />Ask {pool.length} users</Button>
        </form>
        <div className="mt-3 flex flex-wrap gap-2">
          {PRESETS.map((p) => (
            <button key={p} onClick={() => setQ(p)} className={cn("rounded-full px-3 py-1 text-xs ring-1 ring-inset transition",
              q === p ? "bg-brand-50 text-brand-700 ring-brand-200 dark:bg-brand-500/10 dark:text-brand-300 dark:ring-brand-500/30" : "text-zinc-600 ring-zinc-200 hover:bg-zinc-50 dark:text-zinc-400 dark:ring-zinc-800 dark:hover:bg-zinc-800")}>
              {p}
            </button>
          ))}
        </div>
      </Card>

      {done.length > 0 && (
        <div className="mb-4 flex items-center gap-4 text-sm">
          <span className="flex items-center gap-1.5"><CheckCircle2 className="size-4 text-emerald-500" /><b>{answered}</b> answered from authorized context</span>
          <span className="flex items-center gap-1.5 text-zinc-500"><Lock className="size-4" /><b>{done.length - answered}</b> had no access (model not called)</span>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {pool.map((u) => {
          const res = results[uid(u)];
          const denied = res?.state === "done" && res.r.sources.length === 0;
          const ok = res?.state === "done" && !denied;
          return (
            <Card key={uid(u)} className={cn("flex flex-col transition", ok && "ring-1 ring-emerald-500/30", denied && "bg-zinc-50/60 dark:bg-zinc-900/40")}>
              <div className="flex items-start gap-3 border-b border-zinc-100 p-4 dark:border-zinc-800">
                <Avatar user={u} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-sm font-semibold">{u.user_id}<span className="text-xs font-normal text-zinc-400">@{u.tenant_id}</span></div>
                  <div className="mt-1 flex flex-wrap gap-1"><RoleBadges roles={u.roles} /><ClassBadge value={u.clearance} /></div>
                </div>
                {ok && <CheckCircle2 className="size-5 text-emerald-500" />}
                {denied && <Lock className="size-5 text-zinc-400" />}
                {res?.state === "error" && <XCircle className="size-5 text-rose-500" />}
              </div>
              <div className="flex-1 p-4">
                {!res && <p className="text-sm text-zinc-400">Waiting for a question.</p>}
                {res?.state === "queued" && <p className="text-sm text-zinc-400">Queued…</p>}
                {res?.state === "running" && <TypingDots />}
                {res?.state === "error" && <p className="text-sm text-rose-600">{res.error}</p>}
                {res?.state === "done" && (denied
                  ? <p className="text-sm text-zinc-500 italic">{res.r.answer}</p>
                  : <Markdown text={res.r.answer} cites={cites(res.r)} />)}
              </div>
              {res?.state === "done" && (
                <div className="flex flex-wrap items-center gap-1.5 border-t border-zinc-100 px-4 py-2.5 text-[11px] text-zinc-500 dark:border-zinc-800">
                  {[...new Map(res.r.sources.map((s) => [s.doc_id, s])).values()].map((s) => (
                    <span key={s.doc_id} className="flex items-center gap-1"><ClassBadge value={s.classification} /><span className="font-mono">{s.doc_id}</span></span>
                  ))}
                  {denied && <span>no authorized context</span>}
                  <span className="ml-auto">{(res.r.latency_ms / 1000).toFixed(1)}s</span>
                </div>
              )}
            </Card>
          );
        })}
      </div>
    </div>
  );
}
