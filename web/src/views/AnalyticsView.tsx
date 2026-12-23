import { BarChart3 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, fmtDate, type Analytics, type Outcome } from "../api";
import { useToast } from "../components/toast";
import { Button, Card, cn, EmptyState, inputCls, PageHeader, Spinner } from "../components/ui";

const SERIES: { key: Outcome; label: string; color: string }[] = [
  { key: "answered", label: "Answered", color: "var(--viz-1)" },
  { key: "unanswered", label: "No answer found", color: "var(--viz-2)" },
  { key: "failed", label: "Failed or stopped", color: "var(--viz-3)" },
];
const secs = (ms: number | null) => (ms === null ? "–" : `${(ms / 1000).toFixed(1)}s`);
const shortDay = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

export function AnalyticsView() {
  const toast = useToast();
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Analytics | null>(null);
  useEffect(() => { api<Analytics>(`/analytics?days=${days}`).then(setData).catch((e) => toast("error", "Couldn't load analytics", e.message)); }, [days, toast]);
  if (!data) return <div className="flex justify-center p-20"><Spinner className="size-6" /></div>;
  const t = data.totals;
  const rate = t.queries ? `${Math.round((t.answered / t.queries) * 100)}%` : "–";

  return (
    <div className="mx-auto max-w-6xl p-6">
      <PageHeader title="Analytics" description="How your organization uses the assistant, computed from the audit log."
        actions={<select aria-label="Period" className={cn(inputCls, "w-40!")} value={days} onChange={(e) => setDays(+e.target.value)}>{[7, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}</select>} />
      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Tile label="Questions" value={t.queries.toLocaleString()} hint={`from ${t.users} user${t.users === 1 ? "" : "s"}`} />
        <Tile label="Answered" value={rate} hint={`${t.answered.toLocaleString()} answers`} />
        <Tile label="Typical answer time" value={secs(data.latency_ms.p50)} hint={`95% within ${secs(data.latency_ms.p95)}`} />
        <Tile label="Helpful ratings" value={`${data.feedback.up} of ${data.feedback.up + data.feedback.down}`} hint="answers rated by users" />
        <Tile label="Blocked by post-check" value={String(t.blocked_by_postcheck)} hint={t.blocked_by_postcheck ? "Investigate: the index filter leaked" : "should always be 0"} alert={t.blocked_by_postcheck > 0} />
      </div>
      {t.queries === 0 ? <Card><EmptyState icon={<BarChart3 className="size-5" />} title="No questions in this period" /></Card> : <>
        <DailyChart data={data} />
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          <Ranking title="Most used documents" hint="questions whose context included the document" rows={data.top_documents.map((d) => [d.doc_id, d.queries])} />
          <Ranking title="Most active users" hint="questions asked" rows={data.top_users.map((u) => [u.user_id, u.queries])} />
        </div>
        <Card className="mt-6">
          <div className="border-b border-zinc-100 px-5 py-3.5 dark:border-zinc-800"><h2 className="text-sm font-semibold">Questions without an answer</h2><p className="text-xs text-zinc-500">Missing documentation, or people who lack access. Newest first.</p></div>
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {data.unanswered.map((u) => <li key={u.seq} className="flex items-baseline gap-4 px-5 py-2.5 text-sm"><span className="min-w-0 flex-1 break-words">{u.question}</span><span className="shrink-0 text-xs text-zinc-500">{u.user_id} · {fmtDate(u.ts)}</span></li>)}
            {!data.unanswered.length && <li className="px-5 py-4 text-sm text-zinc-400">None in this period</li>}
          </ul>
        </Card>
      </>}
    </div>
  );
}

function Tile({ label, value, hint, alert }: { label: string; value: string; hint: string; alert?: boolean }) {
  return <Card className="p-4"><div className="text-xs text-zinc-500">{label}</div><div className="mt-1 text-2xl font-semibold">{value}</div><div className={cn("mt-0.5 text-[11px]", alert ? "font-medium text-rose-600 dark:text-rose-400" : "text-zinc-500")}>{hint}</div></Card>;
}

/** A clean axis maximum (1, 2, 4, 5 or 10 times a power of ten) with whole-number steps. */
function niceMax(n: number) {
  if (n <= 4) return 4;
  const p = 10 ** Math.floor(Math.log10(n));
  return [1, 2, 4, 5, 10].map((m) => m * p).find((m) => m >= n && m % 2 === 0) ?? 10 * p;
}

function DailyChart({ data }: { data: Analytics }) {
  const [table, setTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const total = (d: Analytics["daily"][number]) => SERIES.reduce((n, s) => n + d[s.key], 0);
  const max = niceMax(Math.max(...data.daily.map(total)));
  const n = data.daily.length;
  const every = Math.ceil(n / 7);
  const h = hover === null ? null : data.daily[hover];
  return (
    <Card className="p-5">
      <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-2">
        <h2 className="text-sm font-semibold">Questions per day</h2>
        <ul className="flex flex-wrap gap-4 text-xs text-zinc-600 dark:text-zinc-400">{SERIES.map((s) => <li key={s.key} className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: s.color }} />{s.label}</li>)}</ul>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setTable((x) => !x)}>{table ? "Show chart" : "Show table"}</Button>
      </div>
      {table ? (
        <div className="max-h-72 overflow-y-auto"><table className="w-full text-sm tabular-nums">
          <thead className="sticky top-0 bg-white text-xs text-zinc-500 dark:bg-zinc-900"><tr><th className="py-1.5 text-left font-semibold">Day</th>{SERIES.map((s) => <th key={s.key} className="text-right font-semibold">{s.label}</th>)}</tr></thead>
          <tbody>{[...data.daily].reverse().map((d) => <tr key={d.date} className="border-t border-zinc-100 dark:border-zinc-800"><td className="py-1.5">{shortDay(d.date)}</td>{SERIES.map((s) => <td key={s.key} className="text-right">{d[s.key]}</td>)}</tr>)}</tbody>
        </table></div>
      ) : (
        <div className="relative pl-8" onMouseLeave={() => setHover(null)}>
          <div className="relative h-56">
            {[0, 0.5, 1].map((f) => <div key={f} className="absolute inset-x-0 border-t border-zinc-200 dark:border-zinc-800" style={{ bottom: `${f * 100}%` }}><span className="absolute -top-2 -left-8 w-6 text-right text-[11px] text-zinc-500 tabular-nums">{max * f}</span></div>)}
            <div className="absolute inset-0 flex">
              {data.daily.map((d, i) => (
                <div key={d.date} onMouseEnter={() => setHover(i)} className={cn("flex h-full min-w-0 flex-1 flex-col-reverse items-center gap-0.5 px-px", hover === i && "bg-zinc-500/10")}>
                  {SERIES.filter((s) => d[s.key] > 0).map((s, j, shown) => <div key={s.key} className={cn("w-full max-w-6", j === shown.length - 1 && "rounded-t")} style={{ height: `${(d[s.key] / max) * 100}%`, background: s.color }} />)}
                </div>
              ))}
            </div>
            {h && hover !== null && (
              <div className="pointer-events-none absolute top-0 z-10 w-44 rounded-lg border border-zinc-200 bg-white p-2.5 text-xs shadow-lg dark:border-zinc-700 dark:bg-zinc-900"
                style={hover < n / 2 ? { left: `calc(${((hover + 1) / n) * 100}% + 6px)` } : { right: `calc(${((n - hover) / n) * 100}% + 6px)` }}>
                <div className="mb-1 font-semibold">{shortDay(h.date)}</div>
                {SERIES.map((s) => <div key={s.key} className="flex items-center gap-1.5"><span className="size-2 rounded-sm" style={{ background: s.color }} /><span className="text-zinc-500">{s.label}</span><b className="ml-auto tabular-nums">{h[s.key]}</b></div>)}
              </div>
            )}
          </div>
          <div className="mt-1.5 flex text-[11px] text-zinc-500">{data.daily.map((d, i) => <div key={d.date} className="relative h-4 min-w-0 flex-1">{(n - 1 - i) % every === 0 && <span className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap">{shortDay(d.date)}</span>}</div>)}</div>
        </div>
      )}
    </Card>
  );
}

function Ranking({ title, hint, rows }: { title: string; hint: string; rows: [string, number][] }) {
  const max = Math.max(1, ...rows.map(([, n]) => n));
  return (
    <Card className="p-5">
      <h2 className="text-sm font-semibold">{title}</h2><p className="mb-3 text-xs text-zinc-500">{hint}</p>
      <ul className="space-y-2.5">{rows.map(([name, n]) => (
        <li key={name} title={`${name}: ${n}`} className="text-sm">
          <div className="mb-1 truncate">{name}</div>
          <div className="flex items-center gap-2 pr-10"><div className="h-2.5 rounded-r" style={{ width: `${(n / max) * 100}%`, background: "var(--viz-1)" }} /><span className="text-xs tabular-nums">{n}</span></div>
        </li>
      ))}</ul>
      {!rows.length && <p className="text-sm text-zinc-400">Nothing yet</p>}
    </Card>
  );
}
