import { CalendarClock, CheckCircle2, FileText, FileUp, History, Lock, PenLine, Search, Shield, Trash2, TriangleAlert, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, CLASS_LEVELS, fmtDate, isAdmin, isOverdue, plural, level, wouldRead, type Classification, type DocVersion, type LibraryDoc, type Profile } from "../api";
import { Markdown } from "../components/Markdown";
import { useToast } from "../components/toast";
import { Badge, Button, Card, ClassBadge, cn, Confirm, Dialog, EmptyState, Field, inputCls, PageHeader, RoleBadges, Skeleton, Spinner, splitList } from "../components/ui";

const FILE_TYPES = ".md,.markdown,.txt,.html,.htm,.pdf,.docx";

interface Props { me: Profile; docs: LibraryDoc[] | null; maxUploadMb: number; onChanged: () => void }

export function DocumentsView({ me, docs, maxUploadMb, onChanged }: Props) {
  const admin = isAdmin(me);
  const [q, setQ] = useState("");
  const [cls, setCls] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [due, setDue] = useState(false);
  const overdue = (docs ?? []).filter(isOverdue).length;
  const shown = (docs ?? []).filter((d) => (!cls || d.classification === cls) && (!due || isOverdue(d)) && `${d.title} ${d.doc_id}`.toLowerCase().includes(q.trim().toLowerCase()));

  return (
    <div className="mx-auto max-w-5xl p-6">
      <PageHeader title="Library" description={admin ? "Documents you can read or manage. Anything classified above your clearance isn't listed." : "Every document you can read. The assistant answers from these and nothing else."}
        actions={admin && <Button variant="primary" onClick={() => setAdding(true)}><FileUp className="size-4" />Add documents</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative min-w-56 flex-1"><Search className="absolute top-2.5 left-3 size-4 text-zinc-400" /><input aria-label="Search documents" className={cn(inputCls, "pl-9")} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search titles…" /></div>
        <select aria-label="Classification" className={cn(inputCls, "w-44!")} value={cls} onChange={(e) => setCls(e.target.value)}><option value="">All classifications</option>{CLASS_LEVELS.map((c) => <option key={c}>{c}</option>)}</select>
        {(overdue > 0 || due) && <Button aria-pressed={due} variant={due ? "primary" : "secondary"} onClick={() => setDue((x) => !x)}><CalendarClock className="size-4" />{overdue} to review</Button>}
      </div>
      <Card>
        {!docs ? <Skeleton /> : !shown.length ? <EmptyState icon={<FileText className="size-5" />} title={docs.length ? "No matching documents" : "No documents yet"} /> : (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {shown.map((d) => (
              <li key={d.doc_id}>
                <button onClick={() => setOpen(d.doc_id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-zinc-50 dark:hover:bg-zinc-800/50">
                  {d.can_read ? <FileText className="size-5 shrink-0 text-zinc-400" /> : <Lock className="size-5 shrink-0 text-zinc-400" />}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 text-sm font-medium"><span className="truncate">{d.title}</span>{isOverdue(d) && <Badge tone="warn">review overdue</Badge>}{Object.keys(d.findings ?? {}).length > 0 && <span title={`Contains: ${Object.keys(d.findings!).join(", ")}`}><TriangleAlert className="size-3.5 text-amber-600" /></span>}</div>
                    <div className="truncate text-xs text-zinc-500"><span className="font-mono">{d.doc_id}</span> · v{d.version} · updated {fmtDate(d.updated_at)}{!d.can_read && " · you manage this but can't read it"}</div>
                  </div>
                  {d.can_manage && <div className="hidden flex-wrap justify-end gap-1 sm:flex"><Grants d={d} /></div>}
                  <ClassBadge value={d.classification} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {adding && <AddDialog me={me} maxUploadMb={maxUploadMb} onChanged={onChanged} onClose={() => setAdding(false)} onSaved={(id) => { setAdding(false); onChanged(); setOpen(id); }} />}
      {open && <DocDrawer key={open} id={open} me={me} onClose={() => setOpen(null)} onChanged={onChanged} />}
    </div>
  );
}

function Grants({ d }: { d: LibraryDoc }) {
  return <><RoleBadges roles={d.allowed_roles ?? []} />{d.allowed_users?.map((u) => <Badge key={u} tone="accent">user: {u}</Badge>)}</>;
}

export function DocDrawer({ id, me, onClose, onChanged }: { id: string; me: Profile; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const [doc, setDoc] = useState<LibraryDoc | null>(null);
  const [tab, setTab] = useState<"text" | "edit" | "access" | "review" | "versions">("text");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    api<LibraryDoc>(`/documents/${id}`).then(setDoc).catch((e) => { toast("error", "Couldn't open the document", e.message); onClose(); });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- onClose is a new function on every render
  }, [id, toast]);
  useEffect(load, [load]);
  const changed = (msg: string) => { toast("success", msg); setTab("text"); load(); onChanged(); };
  const remove = async () => {
    setBusy(true);
    try { await api(`/documents/${id}`, { method: "DELETE" }); toast("success", "Document deleted"); onChanged(); onClose(); }
    catch (e) { toast("error", "Couldn't delete it", (e as Error).message); setBusy(false); setConfirm(false); }
  };
  const tabs = [["text", "Document", FileText], ...(doc?.can_manage ? [...(doc.can_read ? [["edit", "Edit", PenLine]] : []), ["access", "Access", Shield], ["review", "Review", CalendarClock], ["versions", "Versions", History]] : [])] as [typeof tab, string, typeof FileText][];
  return (
    <Dialog side title={doc?.title ?? "Loading…"} onClose={onClose}>
      {!doc ? <Spinner /> : <>
        <div className="mb-4 flex flex-wrap items-center gap-1.5 text-xs text-zinc-500"><ClassBadge value={doc.classification} />{doc.can_manage && <Grants d={doc} />}<span>v{doc.version} · {doc.chunks} chunk{doc.chunks !== 1 && "s"} · {fmtDate(doc.updated_at)}</span></div>
        {tabs.length > 1 && (
          <div className="mb-5 flex gap-1 border-b border-zinc-200 dark:border-zinc-800">
            {tabs.map(([k, label, Icon]) => <button key={k} onClick={() => setTab(k)} className={cn("-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm", tab === k ? "border-brand-600 font-medium" : "border-transparent text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200")}><Icon className="size-3.5" />{label}</button>)}
            <Button size="sm" variant="ghost" className="ml-auto text-rose-600!" onClick={() => setConfirm(true)}><Trash2 className="size-3.5" />Delete</Button>
          </div>
        )}
        {tab === "text" && (doc.can_read ? <Markdown text={doc.text ?? ""} /> : <p className="text-sm text-zinc-500">You can manage this document&apos;s access, but its ACL doesn&apos;t let you read the text.</p>)}
        {tab === "edit" && <EditForm doc={doc} onSaved={() => changed("New version saved")} />}
        {tab === "access" && <AccessForm doc={doc} me={me} onSaved={() => changed("Access updated")} />}
        {tab === "review" && <ReviewForm doc={doc} onSaved={() => changed("Review date saved")} />}
        {tab === "versions" && <Versions doc={doc} onRestored={(v) => changed(`Restored version ${v}`)} />}
      </>}
      {confirm && <Confirm title="Delete this document?" action="Delete" busy={busy} onClose={() => setConfirm(false)} onConfirm={remove}>
        <b>{doc?.title}</b> and all its versions will be removed for good. Saved answers that used it will be withheld.</Confirm>}
    </Dialog>
  );
}

function EditForm({ doc, onSaved }: { doc: LibraryDoc; onSaved: () => void }) {
  const [f, setF] = useState({ title: doc.title, text: doc.text ?? "", note: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      await api("/documents", { method: "POST", body: { ...f, doc_id: doc.doc_id, classification: doc.classification, allowed_roles: doc.allowed_roles, allowed_users: doc.allowed_users } });
      onSaved();
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <form onSubmit={save} className="space-y-4">
      <Field label="Title"><input className={inputCls} required maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
      <Field label="Text" hint="Markdown"><textarea className={cn(inputCls, "min-h-96 font-mono text-[13px]")} required value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} /></Field>
      <Field label="What changed?" hint="optional"><input className={inputCls} maxLength={300} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
      {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
      <Button variant="primary" loading={busy}>Save new version</Button>
    </form>
  );
}

function ReviewForm({ doc, onSaved }: { doc: LibraryDoc; onSaved: () => void }) {
  const [owner, setOwner] = useState(doc.owner ?? "");
  const [date, setDate] = useState(doc.review_by ?? "");
  const [users, setUsers] = useState<Profile[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Profile[]>("/users").then((u) => setUsers(u.filter((x) => x.active))).catch(() => {}); }, []);
  const inMonths = (n: number) => { const d = new Date(); d.setMonth(d.getMonth() + n); return d.toLocaleDateString("sv"); };
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await api(`/documents/${doc.doc_id}/lifecycle`, { method: "PUT", body: { owner, review_by: date || null } }); onSaved(); }
    catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <form onSubmit={save} className="max-w-sm space-y-4">
      <p className="text-sm text-zinc-500">After the review date, answers based on this document warn that it may be out of date.</p>
      <Field label="Owner"><select className={inputCls} required value={users.some((u) => u.user_id === owner) ? owner : ""} onChange={(e) => setOwner(e.target.value)}><option value="" disabled>Choose a person</option>{users.map((u) => <option key={u.user_id} value={u.user_id}>{u.display_name} ({u.user_id})</option>)}</select></Field>
      <Field label="Next review"><input type="date" className={inputCls} value={date} onChange={(e) => setDate(e.target.value)} /></Field>
      <div className="flex gap-1">{([["3 months", 3], ["6 months", 6], ["1 year", 12]] as const).map(([label, n]) => <Button key={n} type="button" size="sm" variant="ghost" onClick={() => setDate(inMonths(n))}>In {label}</Button>)}<Button type="button" size="sm" variant="ghost" onClick={() => setDate("")}>None</Button></div>
      {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
      <Button variant="primary" loading={busy}>Save</Button>
    </form>
  );
}

interface Acl { classification: Classification; roles: string; users: string }

function AclFields({ acl, setAcl, me }: { acl: Acl; setAcl: (a: Acl) => void; me: Profile }) {
  const [users, setUsers] = useState<Profile[]>([]);
  useEffect(() => { api<Profile[]>("/users").then(setUsers).catch(() => {}); }, []);
  const readers = users.filter((u) => u.active && wouldRead(u, { classification: acl.classification, allowed_roles: splitList(acl.roles), allowed_users: splitList(acl.users) }));
  return <>
    <Field label="Classification" hint={`up to your clearance: ${me.clearance}`}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {CLASS_LEVELS.map((c) => {
          const tooHigh = level(c) > level(me.clearance);
          return (
            <label key={c} className={cn("flex items-center justify-center rounded-lg py-2 ring-1 ring-inset has-focus-visible:outline-2", tooHigh ? "cursor-not-allowed opacity-40" : "cursor-pointer",
              acl.classification === c ? "bg-brand-50 ring-2 ring-brand-500 dark:bg-brand-500/10" : "ring-zinc-200 dark:ring-zinc-800")}>
              <input type="radio" className="sr-only" name="classification" disabled={tooHigh} checked={acl.classification === c} onChange={() => setAcl({ ...acl, classification: c })} /><ClassBadge value={c} />
            </label>
          );
        })}
      </div>
    </Field>
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Allowed roles" hint="comma-separated, * = everyone"><input className={inputCls} value={acl.roles} onChange={(e) => setAcl({ ...acl, roles: e.target.value })} /></Field>
      <Field label="Allowed users" hint="optional"><input className={inputCls} value={acl.users} onChange={(e) => setAcl({ ...acl, users: e.target.value })} /></Field>
    </div>
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-zinc-500">Readable by: {readers.length ? readers.map((u) => <Badge key={u.user_id}>{u.user_id}</Badge>) : <span className="font-medium text-rose-600 dark:text-rose-400">nobody</span>}</div>
  </>;
}

function AccessForm({ doc, me, onSaved }: { doc: LibraryDoc; me: Profile; onSaved: () => void }) {
  const [acl, setAcl] = useState<Acl>({ classification: doc.classification, roles: doc.allowed_roles!.join(", "), users: doc.allowed_users!.join(", ") });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await api(`/documents/${doc.doc_id}/access`, { method: "PUT", body: { classification: acl.classification, allowed_roles: splitList(acl.roles), allowed_users: splitList(acl.users) } }); onSaved(); }
    catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <form onSubmit={save} className="space-y-4">
      <AclFields acl={acl} setAcl={setAcl} me={me} />
      <p className="text-xs text-zinc-500">People who lose access also lose saved answers that were based on this document.</p>
      {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
      <Button variant="primary" loading={busy}>Update access</Button>
    </form>
  );
}

function Versions({ doc, onRestored }: { doc: LibraryDoc; onRestored: (v: number) => void }) {
  const toast = useToast();
  const [list, setList] = useState<DocVersion[] | null>(null);
  const [preview, setPreview] = useState<{ version: number; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<DocVersion[]>(`/documents/${doc.doc_id}/versions`).then(setList).catch((e) => toast("error", "Couldn't load versions", e.message)); }, [doc, toast]);
  const run = async (fn: () => Promise<void>) => { setBusy(true); try { await fn(); } catch (e) { toast("error", "That didn't work", (e as Error).message); } finally { setBusy(false); } };
  if (!list) return <Spinner />;
  return (
    <ul className="space-y-2">
      {list.map((v) => (
        <li key={v.version} className="rounded-lg p-3 ring-1 ring-zinc-200 dark:ring-zinc-800">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <b>v{v.version}</b><ClassBadge value={v.classification} /><span className="text-xs text-zinc-500">{v.created_by} · {fmtDate(v.created_at)}</span>
            <span className="ml-auto flex gap-1">
              {v.can_read && doc.can_read && <Button size="sm" variant="ghost" disabled={busy} onClick={() => preview?.version === v.version ? setPreview(null) : run(async () => setPreview(await api(`/documents/${doc.doc_id}/versions/${v.version}`)))}>{preview?.version === v.version ? "Hide" : "View"}</Button>}
              {v.version !== doc.version && <Button size="sm" disabled={busy} onClick={() => run(async () => { await api(`/documents/${doc.doc_id}/versions/${v.version}/restore`, { method: "POST" }); onRestored(v.version); })}>Restore</Button>}
            </span>
          </div>
          {v.note && <p className="mt-1 text-xs text-zinc-500">{v.note}</p>}
          {preview?.version === v.version && <pre className="mt-3 max-h-80 overflow-y-auto rounded-lg bg-zinc-50 p-3 font-sans text-[13px] whitespace-pre-wrap dark:bg-zinc-950">{preview.text}</pre>}
        </li>
      ))}
    </ul>
  );
}

function AddDialog({ me, maxUploadMb, onClose, onSaved, onChanged }: { me: Profile; maxUploadMb: number; onClose: () => void; onChanged: () => void; onSaved: (id: string) => void }) {
  const toast = useToast();
  const [mode, setMode] = useState<"upload" | "write">("upload");
  const [files, setFiles] = useState<File[]>([]);
  const [results, setResults] = useState<Record<string, string>>({}); // file name -> "ok" or what went wrong
  const many = mode === "upload" && files.length > 1;
  const [over, setOver] = useState(false);
  const [f, setF] = useState({ doc_id: "", title: "", text: "" });
  const [acl, setAcl] = useState<Acl>({ classification: level(me.clearance) >= 1 ? "internal" : "public", roles: "*", users: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pick = (list: FileList | null) => {
    if (!list?.length) return;
    const all = [...list];
    const big = all.find((x) => x.size > maxUploadMb * 1024 * 1024);
    if (big) return setErr(`${big.name} is larger than ${maxUploadMb} MB.`);
    setErr(null); setResults({}); setFiles(all);
    setF((o) => ({ ...o, title: all.length === 1 ? all[0].name.replace(/\.[^.]+$/, "") : "" }));
  };
  const upload = (file: File, title: string, id: string) => {
    const body = new FormData();
    body.set("file", file);
    for (const [k, v] of Object.entries({ title, doc_id: id, classification: acl.classification, allowed_roles: acl.roles, allowed_users: acl.users })) body.set(k, v);
    return api<{ doc_id: string; chunks: number }>("/documents/upload", { method: "POST", body });
  };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (mode === "upload" && !files.length) return setErr("Choose a file first.");
    setBusy(true); setErr(null);
    if (many) { // one after the other: embedding is the slow part and runs on one GPU
      const out: Record<string, string> = { ...results };
      for (const x of files) {
        if (out[x.name] === "ok") continue;
        try { await upload(x, "", ""); out[x.name] = "ok"; } catch (e) { out[x.name] = (e as Error).message; }
        setResults({ ...out });
      }
      const failed = files.filter((x) => out[x.name] !== "ok").length;
      setBusy(false); onChanged();
      if (failed) return setErr(`${plural(failed, "file")} couldn't be added.`);
      toast("success", `${files.length} documents added`);
      return onClose();
    }
    const id = f.doc_id.trim() || f.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
    try {
      let r: { doc_id: string; chunks: number };
      if (mode === "upload") {
        r = await upload(files[0], f.title, id);
      } else {
        r = await api("/documents", { method: "POST", body: { doc_id: id, title: f.title.trim(), text: f.text, classification: acl.classification, allowed_roles: splitList(acl.roles), allowed_users: splitList(acl.users) } });
      }
      toast("success", "Document added", `Split into ${r.chunks} searchable chunk${r.chunks === 1 ? "" : "s"}.`);
      onSaved(r.doc_id);
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <Dialog wide title="Add documents" onClose={onClose}>
      <form onSubmit={save} className="space-y-5">
        <div className="inline-flex rounded-lg bg-zinc-100 p-0.5 text-sm dark:bg-zinc-800">
          {(["upload", "write"] as const).map((m) => <button type="button" key={m} onClick={() => setMode(m)} className={cn("rounded-md px-3 py-1", mode === m && "bg-white font-medium shadow-sm dark:bg-zinc-950")}>{m === "upload" ? "Upload a file" : "Write text"}</button>)}
        </div>
        {mode === "upload" && (
          <label onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files); }}
            className={cn("flex cursor-pointer flex-col items-center gap-1 rounded-xl border-2 border-dashed px-4 py-8 text-center text-sm has-focus-visible:border-brand-500", over ? "border-brand-500 bg-brand-50/50 dark:bg-brand-500/10" : "border-zinc-300 dark:border-zinc-700")}>
            <FileUp className="size-6 text-zinc-400" />
            {files.length ? <b>{many ? `${files.length} files` : files[0].name}</b> : <span><b>Choose files</b> or drop them here</span>}
            <span className="text-xs text-zinc-500">PDF, Word, Markdown, HTML or text, up to {maxUploadMb} MB</span>
            <input type="file" multiple className="sr-only" accept={FILE_TYPES} onChange={(e) => pick(e.target.files)} />
          </label>
        )}
        {many ? <>
          <ul className="max-h-40 space-y-1.5 overflow-y-auto text-sm">{files.map((x) => <li key={x.name} className="flex items-center gap-2">{results[x.name] === "ok" ? <CheckCircle2 className="size-4 shrink-0 text-emerald-600" /> : results[x.name] ? <XCircle className="size-4 shrink-0 text-rose-600" /> : <FileText className="size-4 shrink-0 text-zinc-400" />}<span className="truncate">{x.name}</span>{results[x.name] && results[x.name] !== "ok" && <span className="text-xs text-rose-600 dark:text-rose-400">{results[x.name]}</span>}</li>)}</ul>
          <p className="text-xs text-zinc-500">All of them get the access settings below. Titles come from the file names.</p>
        </> : <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Title"><input className={inputCls} required maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
          <Field label="Document ID" hint="optional, used in citations"><input className={inputCls} pattern="[a-z0-9][a-z0-9_\-]*" maxLength={63} value={f.doc_id} onChange={(e) => setF({ ...f, doc_id: e.target.value })} placeholder="from the title" /></Field>
        </div>}
        {mode === "write" && <Field label="Text" hint="Markdown"><textarea className={cn(inputCls, "min-h-48")} required value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} /></Field>}
        <AclFields acl={acl} setAcl={setAcl} me={me} />
        {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
        <div className="flex justify-end gap-2"><Button type="button" onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy}>{many ? `Add ${files.length} documents` : "Add document"}</Button></div>
      </form>
    </Dialog>
  );
}
