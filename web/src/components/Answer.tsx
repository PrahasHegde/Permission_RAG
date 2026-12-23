import { Bot, Check, ChevronDown, Copy, EyeOff, FileText, Lock, RotateCcw, ThumbsDown, ThumbsUp, TriangleAlert, X } from "lucide-react";
import { useMemo, useState } from "react";
import { CLASS_LEVELS, isOverdue, plural, type LibraryDoc, type QueryResponse, type RetrievalFilter, type SavedMessage, type Source } from "../api";
import { Markdown, type Cites } from "./Markdown";
import { providerName } from "./ProviderStatus";
import { Badge, Button, ClassBadge, cn, IconButton, TypingDots } from "./ui";

export type ChatMessage = Omit<SavedMessage, "status" | "question"> & { question: string | null; status: SavedMessage["status"] | "pending" | "streaming" };

interface Actions { onRate?: (v: 1 | -1) => void; onRequest?: () => void; onRetry?: () => void }
interface Props extends Actions { msg: ChatMessage; docs: LibraryDoc[]; openSource: Source | null; onSource: (s: Source) => void }

/** One question and its answer. Used for your own chats and, without the actions, for shared ones. */
export function Exchange({ msg, ...rest }: Props) {
  return (
    <article className="space-y-5">
      {msg.question !== null && <div className="flex justify-end"><div className="max-w-[85%] rounded-2xl rounded-br-md bg-zinc-200/70 px-4 py-2.5 text-[15px] break-words whitespace-pre-wrap dark:bg-zinc-800">{msg.question}</div></div>}
      <div className="flex gap-3 sm:gap-4">
        <div className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-brand-600 text-white"><Bot className="size-4" /></div>
        <div className="min-w-0 flex-1 space-y-3">
          {msg.status === "pending" && <div role="status" className="flex items-center gap-2 pt-1 text-sm text-zinc-500"><TypingDots />Searching documents you can read</div>}
          {msg.withheld && <Note icon={<Lock className="size-4" />}>{msg.question === null ? "This part is hidden. It uses documents you don't have access to." : "This answer is withheld. It was based on documents you no longer have access to."}</Note>}
          {msg.response && <Answer msg={msg} r={msg.response} {...rest} />}
          {msg.status === "error" && <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"><span className="min-w-0 flex-1">{msg.error ?? "This answer failed."}</span>{rest.onRetry && <Button size="sm" onClick={rest.onRetry}>Try again</Button>}</div>}
          {msg.status === "cancelled" && <p className="text-xs text-zinc-500">Stopped before the answer was finished.</p>}
        </div>
      </div>
    </article>
  );
}

function Note({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) {
  return <div className="flex gap-2.5 rounded-xl bg-zinc-100 px-4 py-3 text-sm text-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"><span className="mt-0.5 shrink-0 text-zinc-400">{icon}</span><div>{children}</div></div>;
}

function Answer({ msg, r, docs, openSource, onSource, onRate, onRequest, onRetry }: Omit<Props, "msg"> & { msg: ChatMessage; r: QueryResponse }) {
  const [details, setDetails] = useState(false);
  const [copied, setCopied] = useState(false);
  const done = msg.status === "ok";
  const notFound = done && r.answer.includes("I couldn't find information about that in the documents available to you.");
  // `sources` is a new array on every token, so key on its content to keep the Markdown memoized pieces stable.
  const key = r.sources.map((s) => s.chunk_id).join("|");
  const cites = useMemo<Cites>(() => {
    const m: Cites = new Map();
    for (const s of r.sources) if (!m.has(s.doc_id)) m.set(s.doc_id, { n: m.size + 1, title: s.title });
    return m;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const cited = r.sources.filter((s) => s.cited);
  // While streaming, `cited` isn't known yet. An answer that cites nothing still shows what it was given.
  const shown = [...new Map((done && cited.length ? cited : r.sources).map((s) => [s.doc_id, s])).values()];
  const overdue = done ? docs.filter((d) => isOverdue(d) && cited.some((s) => s.doc_id === d.doc_id)) : [];
  const masked = Object.values(r.masked ?? {}).reduce((a, b) => a + b, 0);
  const copy = async () => {
    const text = r.answer.replace(/\[([a-z0-9][a-z0-9_-]*)\]/g, (w, id: string) => (cites.has(id) ? `[${cites.get(id)!.title}]` : w));
    await navigator.clipboard.writeText(text);
    setCopied(true); setTimeout(() => setCopied(false), 1500);
  };

  return (
    <>
      {r.answer ? <Markdown text={r.answer} cites={cites} onCite={(id) => { const s = r.sources.find((x) => x.doc_id === id); if (s) onSource(s); }} /> : msg.status === "streaming" && <TypingDots />}
      {notFound && (
        <Note icon={<EyeOff className="size-4" />}>
          {r.sources.length ? "The passages found don't answer this." : "Nothing you can read was relevant, so the model was never called."} It may not be documented, or you may not have access.
          {onRequest && <div className="mt-2.5"><Button size="sm" onClick={onRequest}>Request access</Button></div>}
        </Note>
      )}
      {r.unknown_citations.length > 0 && <Note icon={<TriangleAlert className="size-4 text-amber-600" />}>The model cited {r.unknown_citations.join(", ")}, which isn&apos;t among its sources. Check this answer before relying on it.</Note>}
      {overdue.length > 0 && <Note icon={<TriangleAlert className="size-4 text-amber-600" />}>{overdue.map((d) => d.title).join(", ")} {overdue.length > 1 ? "are" : "is"} overdue for review and may be out of date.</Note>}
      {!notFound && shown.length > 0 && (
        <ul aria-label="Sources" className="flex flex-wrap gap-2">
          {shown.map((s) => (
            <li key={s.doc_id} className="max-w-full"><button onClick={() => onSource(s)} aria-pressed={openSource?.chunk_id === s.chunk_id}
              className={cn("flex max-w-full items-center gap-2 rounded-lg py-1.5 pr-2 pl-1.5 text-[13px] ring-1 transition ring-inset hover:bg-white hover:shadow-sm dark:hover:bg-zinc-900", openSource?.chunk_id === s.chunk_id ? "bg-white ring-brand-500 dark:bg-zinc-900" : "ring-zinc-200 dark:ring-zinc-800")}>
              <span className="flex size-5 shrink-0 items-center justify-center rounded-md bg-brand-100 text-[11px] font-semibold text-brand-800 dark:bg-brand-500/20 dark:text-brand-200">{cites.get(s.doc_id)!.n}</span>
              <span className="truncate">{s.title}</span><ClassBadge value={s.classification} />
            </button></li>
          ))}
        </ul>
      )}
      {msg.status !== "streaming" && (
        <div className="-ml-2 flex flex-wrap items-center gap-0.5 text-xs text-zinc-500">
          <IconButton label={copied ? "Copied" : "Copy answer"} onClick={copy}>{copied ? <Check className="size-4 text-emerald-600" /> : <Copy className="size-4" />}</IconButton>
          {done && onRate && <>
            <IconButton label="Helpful" active={msg.feedback === 1} onClick={() => onRate(1)}><ThumbsUp className={cn("size-4", msg.feedback === 1 && "fill-current")} /></IconButton>
            <IconButton label="Not helpful" active={msg.feedback === -1} onClick={() => onRate(-1)}><ThumbsDown className={cn("size-4", msg.feedback === -1 && "fill-current")} /></IconButton>
          </>}
          {onRetry && <IconButton label="Ask again" onClick={onRetry}><RotateCcw className="size-4" /></IconButton>}
          <button onClick={() => setDetails((d) => !d)} aria-expanded={details} className="ml-1 flex h-8 items-center gap-1 rounded-lg px-2 hover:bg-zinc-100 dark:hover:bg-zinc-800">How this was answered<ChevronDown className={cn("size-3.5 transition", details && "rotate-180")} /></button>
          {masked > 0 && <Badge tone="accent" className="ml-1"><EyeOff className="size-3" />{plural(masked, "sensitive value")} hidden from the model</Badge>}
        </div>
      )}
      {details && <Details r={r} onSource={onSource} />}
    </>
  );
}

function Details({ r, onSource }: { r: QueryResponse; onSource: (s: Source) => void }) {
  const t = r.retrieval;
  const step = (n: number, title: string, body: React.ReactNode) => (
    <li className="flex gap-3"><span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-zinc-200 text-xs font-semibold dark:bg-zinc-800">{n}</span><div className="min-w-0 flex-1 pt-0.5"><div className="font-medium">{title}</div><div className="mt-1 text-zinc-600 dark:text-zinc-400">{body}</div></div></li>
  );
  let n = 0;
  return (
    <ol className="animate-fade-in space-y-4 rounded-xl bg-zinc-100/70 p-4 text-[13px] dark:bg-zinc-900">
      {r.filter && step(++n, "Limited to what your account may read", <FilterSummary f={r.filter} />)}
      {t && step(++n, "Searched within that limit", <>By {t.mode === "hybrid" ? "meaning and keywords" : "meaning"}{t.queries.length > 1 && ", together with your previous question"}. {plural(t.candidates, "candidate")}, {t.below_cutoff} dropped as irrelevant.</>)}
      {step(++n, "Checked every passage again", <>
        {plural(r.sources.length, "passage")} passed, <span className={r.blocked ? "font-semibold text-rose-600" : ""}>{r.blocked} blocked</span>.
        {r.sources.length > 0 && <ul className="mt-2 space-y-1">{r.sources.map((s) => <li key={s.chunk_id}><button onClick={() => onSource(s)} className="flex w-full items-center gap-2 text-left hover:text-zinc-900 dark:hover:text-zinc-100"><FileText className="size-3.5 shrink-0" /><span className="truncate">{s.title}</span>{s.cited && <Badge tone="accent">cited</Badge>}<span className="ml-auto shrink-0 tabular-nums">{Math.round((1 - s.distance) * 100)}% similar</span></button></li>)}</ul>}
      </>)}
      {step(++n, r.model ? "Written by the model" : "Model not called", r.model ? `${r.model} via ${providerName(r.provider)}, ${(r.latency_ms / 1000).toFixed(1)}s in total` : "There was nothing to answer from.")}
      {step(++n, "Recorded in the audit log", <span className="font-mono text-xs break-all">{r.request_id}</span>)}
    </ol>
  );
}

export function FilterSummary({ f }: { f: RetrievalFilter }) {
  const row = (k: string, v: React.ReactNode) => <div className="flex gap-2"><dt className="w-32 shrink-0 text-zinc-500">{k}</dt><dd className="min-w-0">{v}</dd></div>;
  return (
    <dl className="space-y-0.5 text-[13px]">
      {row("Organization", f.tenant_id)}
      {row("Classification", `${CLASS_LEVELS[f.max_class_level]} or lower`)}
      {row("Open to", `${f.roles_any.map((r) => (r === "*" ? "every role" : `role ${r}`)).join(", ")}, or ${f.user_id} by name`)}
    </dl>
  );
}

/** The passage behind a citation, next to the answer. */
export function SourcePanel({ source: s, onClose, onOpenDoc }: { source: Source; onClose: () => void; onOpenDoc: (id: string) => void }) {
  return (
    <aside aria-label="Source" className="fixed inset-y-0 right-0 z-30 flex w-full max-w-md animate-slide-in flex-col border-l border-zinc-200 bg-white shadow-2xl xl:static xl:w-96 xl:animate-fade-in xl:shadow-none dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-start gap-3 border-b border-zinc-100 p-4 dark:border-zinc-800">
        <div className="min-w-0 flex-1"><h2 className="font-semibold">{s.title}</h2><div className="mt-1.5 flex items-center gap-2 text-xs text-zinc-500"><ClassBadge value={s.classification} />{Math.round((1 - s.distance) * 100)}% similar to the question</div></div>
        <IconButton label="Close source" onClick={onClose}><X className="size-4" /></IconButton>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <p className="mb-3 text-xs text-zinc-500">The passage the model was given:</p>
        <div className="border-l-2 border-brand-500 pl-4"><Markdown text={s.text} /></div>
      </div>
      <div className="border-t border-zinc-100 p-4 dark:border-zinc-800"><Button className="w-full" onClick={() => onOpenDoc(s.doc_id)}><FileText className="size-4" />Open the full document</Button></div>
    </aside>
  );
}
