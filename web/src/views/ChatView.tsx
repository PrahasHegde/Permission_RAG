import { ArrowUp, Check, CheckCircle2, Circle, Download, Link2, Lock, Share2, ShieldCheck, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, isAdmin, streamChat, uid, type Conversation, type LibraryDoc, type Matrix, type Profile, type SavedMessage, type Source, type Workspace } from "../api";
import { Exchange, SourcePanel, type ChatMessage } from "../components/Answer";
import { useToast } from "../components/toast";
import { Avatar, Button, ClassBadge, cn, Dialog, inputCls, RoleBadges, Skeleton } from "../components/ui";
import { RequestDialog } from "./RequestsView";

const DEMO_SUGGESTIONS = [
  "What are the salary bands for senior engineers?",
  "What was Q3 revenue and are we acquiring anyone?",
  "How does the payments service handle failover?",
  "How many PTO days do I get?",
];

interface Props {
  user: Profile;
  docs: LibraryDoc[] | null;
  matrix: Matrix | null; // demo mode only: also shows what is hidden from this user
  demo: boolean;
  workspace: Workspace;
  conversationId: string | null;
  /** A question typed elsewhere (command palette). `id` changes for every new one. */
  incoming: { id: number; q: string } | null;
  /** Called when an answer starts (a new conversation has its ID now) and again when it is saved. */
  onSaved: (id: string) => void;
  onOpenDoc: (id: string) => void;
  onGo: (page: string) => void;
}

export function ChatView({ user, docs, matrix, demo, workspace, conversationId, incoming, onSaved, onOpenDoc, onGo }: Props) {
  const toast = useToast();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conv, setConv] = useState<{ title: string; shared: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  const [input, setInput] = useState("");
  const [requesting, setRequesting] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const [source, setSource] = useState<Source | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const shownId = useRef<string | null>(null); // the conversation `messages` belongs to
  const abort = useRef<AbortController | null>(null);
  const busy = messages.some((m) => m.status === "pending" || m.status === "streaming");

  useEffect(() => {
    if (conversationId === shownId.current) return; // our own new conversation just got its ID
    abort.current?.abort();
    shownId.current = conversationId;
    setMessages([]); setConv(null); setSource(null);
    textarea.current?.focus();
    if (!conversationId) return setLoading(false);
    setLoading(true);
    let stale = false;
    api<Conversation & { messages: SavedMessage[] }>(`/conversations/${conversationId}`)
      .then((c) => { if (!stale) { setMessages(c.messages); setConv({ title: c.title, shared: !!c.shared }); } })
      .catch((e) => { if (!stale) toast("error", "Couldn't open the conversation", e.message); })
      .finally(() => { if (!stale) setLoading(false); });
    return () => { stale = true; };
  }, [conversationId, toast]);
  useEffect(() => () => abort.current?.abort(), []);

  // Follow the answer as it grows, unless the user has scrolled up to read.
  const pinned = useRef(true);
  useEffect(() => { if (pinned.current) scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); }, [messages]);

  const ask = async (question: string) => {
    const q = question.trim();
    if (!q || busy || loading) return;
    let key: string = crypto.randomUUID();
    const ctl = new AbortController();
    const update = (fn: (m: ChatMessage) => ChatMessage) => {
      const id = key; // React runs the updater later, when `key` may already have changed
      if (abort.current === ctl) setMessages((ms) => ms.map((m) => (m.id === id ? fn(m) : m)));
    };
    abort.current = ctl;
    pinned.current = true;
    setInput("");
    if (textarea.current) textarea.current.style.height = "auto";
    setMessages((m) => [...m, { id: key, question: q, status: "pending", error: null, feedback: null, withheld: false, response: null, created_at: new Date().toISOString() }]);
    let cid = shownId.current;
    try {
      await streamChat(q, cid, {
        start: ({ conversation_id, message_id, ...response }) => {
          if (ctl.signal.aborted) return;
          update((m) => ({ ...m, id: message_id, status: "streaming", response }));
          key = message_id; cid = shownId.current = conversation_id;
          setConv((c) => c ?? { title: q, shared: false });
          onSaved(conversation_id);
        },
        token: (t) => update((m) => ({ ...m, response: { ...m.response!, answer: m.response!.answer + t } })),
        done: (response) => update((m) => ({ ...m, status: "ok", response })),
      }, ctl.signal);
    } catch (e) {
      update((m) => (ctl.signal.aborted ? { ...m, status: "cancelled" } : { ...m, status: "error", error: (e as Error).message }));
    }
    const id = cid;
    // After a stop, the server saves the partial answer once it notices the closed connection.
    if (id) setTimeout(() => { if (shownId.current === id) onSaved(id); }, ctl.signal.aborted ? 1000 : 0);
  };

  const handled = useRef(incoming?.id);
  useEffect(() => {
    if (!incoming || handled.current === incoming.id || conversationId !== null) return;
    handled.current = incoming.id;
    ask(incoming.q);
  });

  const rate = async (m: ChatMessage, value: 1 | -1) => {
    const next = m.feedback === value ? null : value;
    const show = (feedback: ChatMessage["feedback"]) => setMessages((ms) => ms.map((x) => (x.id === m.id ? { ...x, feedback } : x)));
    show(next);
    try { await api(`/messages/${m.id}/feedback`, { method: "PUT", body: { value: next } }); }
    catch (e) { toast("error", "Couldn't save your rating", (e as Error).message); show(m.feedback); }
  };

  const download = () => {
    const md = messages.map((m) => `## ${m.question}\n\n${m.withheld ? "_Withheld: you no longer have access to its sources._" : m.response?.answer ?? `_${m.error}_`}`).join("\n\n");
    const url = URL.createObjectURL(new Blob([`# ${conv?.title ?? "Conversation"}\n\n${md}\n`], { type: "text/markdown" }));
    Object.assign(document.createElement("a"), { href: url, download: "conversation.md" }).click();
    URL.revokeObjectURL(url);
  };

  const composer = (
    <form onSubmit={(e) => { e.preventDefault(); ask(input); }}
      className="relative rounded-2xl bg-white shadow-sm ring-1 ring-zinc-300/80 transition-shadow focus-within:shadow-md focus-within:ring-2 focus-within:ring-brand-500 dark:bg-zinc-900 dark:ring-zinc-700">
      <textarea ref={textarea} autoFocus rows={1} maxLength={2000} value={input} aria-label="Question" placeholder={messages.length ? "Ask a follow-up…" : "Ask anything about your documents…"}
        onChange={(e) => { setInput(e.target.value); e.target.style.height = "auto"; e.target.style.height = `${Math.min(e.target.scrollHeight, 200)}px`; }}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(input); } }}
        className="block w-full resize-none bg-transparent py-4 pr-14 pl-4 text-[15px] outline-none placeholder:text-zinc-400" />
      {busy
        ? <button type="button" onClick={() => abort.current?.abort()} aria-label="Stop" className="absolute right-3 bottom-3 flex size-8 items-center justify-center rounded-lg bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"><Square className="size-3.5 fill-current" /></button>
        : <button type="submit" disabled={!input.trim() || loading} aria-label="Send" className="absolute right-3 bottom-3 flex size-8 items-center justify-center rounded-lg bg-brand-600 text-white transition hover:bg-brand-500 disabled:bg-zinc-200 disabled:text-zinc-400 dark:disabled:bg-zinc-800"><ArrowUp className="size-4" /></button>}
    </form>
  );
  const footnote = <p className="mt-2.5 flex items-center justify-center gap-1.5 text-center text-xs text-zinc-500"><ShieldCheck className="size-3.5 shrink-0" />{workspace.notice || "Answers use only documents you can read. Questions are recorded in the audit log."}</p>;
  const empty = messages.length === 0 && !loading;

  return (
    <div className="flex h-full">
      <div className="flex min-w-0 flex-1 flex-col">
        {empty ? (
          <div className="flex-1 overflow-y-auto px-4 sm:px-6">
            <div className="mx-auto flex min-h-full max-w-2xl flex-col justify-center py-10">
              <h1 className="mb-2 text-center text-3xl font-semibold tracking-tight text-balance">{greeting()}, {user.display_name.split(" ")[0]}</h1>
              <p className="mb-8 text-center text-[15px] text-zinc-500 dark:text-zinc-400">{workspace.welcome || "Ask a question and get an answer with its sources."}</p>
              {composer}
              {footnote}
              <Suggestions list={workspace.suggestions.length ? workspace.suggestions : demo ? DEMO_SUGGESTIONS : []} onAsk={ask} />
              {isAdmin(user) && !demo && <Setup docs={docs} workspace={workspace} onGo={onGo} />}
              {demo && <DemoAccess user={user} docs={docs ?? []} matrix={matrix} onOpenDoc={onOpenDoc} />}
            </div>
          </div>
        ) : <>
          <div ref={scroller} className="flex-1 overflow-y-auto" onScroll={(e) => { const el = e.currentTarget; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
            <div className="mx-auto max-w-3xl px-4 pt-4 pb-10 sm:px-6">
              {!busy && !loading && <div className="mb-4 flex justify-end gap-1"><Button size="sm" variant="ghost" onClick={() => setSharing(true)}><Share2 className="size-3.5" />{conv?.shared ? "Shared" : "Share"}</Button><Button size="sm" variant="ghost" onClick={download}><Download className="size-3.5" />Export</Button></div>}
              {loading ? <Skeleton /> : <div className="space-y-10">{messages.map((m, i) => (
                <Exchange key={m.id} msg={m} docs={docs ?? []} openSource={source} onSource={setSource} onRate={(v) => rate(m, v)} onRequest={() => setRequesting(m.question)}
                  onRetry={i === messages.length - 1 && !busy ? () => ask(m.question!) : undefined} />
              ))}</div>}
            </div>
          </div>
          <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6">{composer}{footnote}</div>
        </>}
      </div>
      {source && <SourcePanel source={source} onClose={() => setSource(null)} onOpenDoc={onOpenDoc} />}
      {requesting !== null && <RequestDialog topic={requesting} onClose={() => setRequesting(null)} />}
      {sharing && conversationId && conv && <ShareDialog id={conversationId} shared={conv.shared} onChange={(shared) => { setConv({ ...conv, shared }); onSaved(conversationId); }} onClose={() => setSharing(false)} />}
    </div>
  );
}

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Hello" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

function Suggestions({ list, onAsk }: { list: string[]; onAsk: (q: string) => void }) {
  if (!list.length) return null;
  return <div className="mt-6 flex flex-wrap justify-center gap-2">{list.map((q) => <button key={q} onClick={() => onAsk(q)} className="rounded-full bg-white px-3.5 py-1.5 text-left text-sm text-zinc-700 ring-1 ring-zinc-200 transition ring-inset hover:text-brand-700 hover:ring-brand-400 dark:bg-zinc-900 dark:text-zinc-300 dark:ring-zinc-800 dark:hover:text-brand-300">{q}</button>)}</div>;
}

/** First steps for the admin of a new workspace. Disappears once they are done. */
function Setup({ docs, workspace, onGo }: { docs: LibraryDoc[] | null; workspace: Workspace; onGo: (p: string) => void }) {
  const [people, setPeople] = useState<number | null>(null);
  useEffect(() => { api<Profile[]>("/users").then((u) => setPeople(u.length)).catch(() => {}); }, []);
  if (docs === null || people === null) return null;
  const steps = [
    { done: docs.length > 0, label: "Add your first documents", page: "library" },
    { done: people > 1, label: "Invite people", page: "users" },
    { done: !!workspace.name, label: "Name and brand the workspace", page: "workspace" },
  ];
  if (steps.every((s) => s.done)) return null;
  return (
    <div className="mt-8 rounded-2xl bg-white p-2 ring-1 ring-zinc-200 ring-inset dark:bg-zinc-900 dark:ring-zinc-800">
      <h2 className="px-3 pt-2 pb-1 text-sm font-semibold">Finish setting up</h2>
      {steps.map((s) => <button key={s.page} onClick={() => onGo(s.page)} className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800">{s.done ? <CheckCircle2 className="size-4 text-emerald-600" /> : <Circle className="size-4 text-zinc-400" />}<span className={cn(s.done && "text-zinc-500 line-through")}>{s.label}</span></button>)}
    </div>
  );
}

function DemoAccess({ user, docs, matrix, onOpenDoc }: { user: Profile; docs: LibraryDoc[]; matrix: Matrix | null; onOpenDoc: (id: string) => void }) {
  const readable = docs.filter((d) => d.can_read);
  const hidden = matrix?.documents.filter((d) => d.tenant_id === user.tenant_id && !d.access[uid(user)]) ?? [];
  const col = "min-w-0 flex-1 p-4";
  return (
    <section className="mt-10 rounded-2xl bg-white ring-1 ring-zinc-200 ring-inset dark:bg-zinc-900 dark:ring-zinc-800">
      <div className="flex flex-wrap items-center gap-2 border-b border-zinc-100 px-4 py-3 text-sm dark:border-zinc-800"><Avatar user={user} size="sm" /><b>{user.user_id}</b><RoleBadges roles={user.roles} /><ClassBadge value={user.clearance} /><span className="ml-auto text-xs text-zinc-500">Demo: switch users at the top right and compare</span></div>
      <div className="flex flex-col divide-y divide-zinc-100 sm:flex-row sm:divide-x sm:divide-y-0 dark:divide-zinc-800">
        <div className={col}><h2 className="mb-2 text-xs font-medium text-zinc-500">Can read</h2><ul className="space-y-1.5">{readable.map((d) => <li key={d.doc_id}><button onClick={() => onOpenDoc(d.doc_id)} className="flex w-full items-center gap-2 text-left text-sm hover:text-brand-600"><Check className="size-3.5 shrink-0 text-emerald-600" /><span className="truncate">{d.title}</span></button></li>)}</ul></div>
        <div className={col}><h2 className="mb-2 text-xs font-medium text-zinc-500">Hidden (only the demo shows this)</h2><ul className="space-y-1.5">{hidden.map((d) => <li key={d.doc_id} className="flex items-center gap-2 text-sm text-zinc-500"><Lock className="size-3.5 shrink-0" /><span className="truncate">{d.title}</span></li>)}{!hidden.length && <li className="text-sm text-zinc-500">Nothing</li>}</ul></div>
      </div>
    </section>
  );
}

function ShareDialog({ id, shared, onChange, onClose }: { id: string; shared: boolean; onChange: (s: boolean) => void; onClose: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const link = `${location.origin}/#shared/${id}`;
  const set = async (on: boolean) => {
    setBusy(true);
    try { await api(`/conversations/${id}/share`, { method: "PUT", body: { shared: on } }); onChange(on); }
    catch (e) { toast("error", "Couldn't change sharing", (e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog title="Share this conversation" onClose={onClose}>
      <p className="text-sm text-zinc-600 dark:text-zinc-300">Anyone in your organization with the link can open it, but each person <b>only sees the parts based on documents they can read</b>. The rest is hidden, including your question.</p>
      {shared ? <>
        <div className="mt-4 flex gap-2"><input readOnly aria-label="Link" value={link} onFocus={(e) => e.target.select()} className={inputCls} /><Button variant="primary" className="shrink-0" onClick={async () => { await navigator.clipboard.writeText(link); setCopied(true); }}><Link2 className="size-4" />{copied ? "Copied" : "Copy link"}</Button></div>
        <Button size="sm" variant="ghost" className="mt-4" loading={busy} onClick={() => set(false)}>Stop sharing</Button>
      </> : <Button variant="primary" className="mt-5" loading={busy} onClick={() => set(true)}>Create link</Button>}
    </Dialog>
  );
}
