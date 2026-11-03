import { FileText, Lock, ShieldAlert, Upload } from "lucide-react";
import { useState } from "react";
import { api, CLASS_LEVELS, uid, type Classification, type Matrix, type User } from "../api";
import { useToast } from "../components/toast";
import { Badge, Button, Card, ClassBadge, cn, inputCls, PageHeader } from "../components/ui";

export function DocumentsView({ user, matrix, onIndexed }: { user: User; matrix: Matrix | null; onIndexed: () => void }) {
  const toast = useToast();
  const isAdmin = user.roles.includes("admin");
  const [form, setForm] = useState({ doc_id: "", title: "", text: "", classification: "internal" as Classification, roles: "*", users: "" });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
  const docs = matrix?.documents.filter((d) => d.tenant_id === user.tenant_id) ?? [];
  const tenantUsers = matrix?.users.filter((u) => u.tenant_id === user.tenant_id) ?? [];
  const willSee = tenantUsers.filter((u) => {
    const lvl = CLASS_LEVELS.indexOf(form.classification);
    const roles = list(form.roles);
    return CLASS_LEVELS.indexOf(u.clearance) >= lvl && (roles.includes("*") || u.roles.some((r) => roles.includes(r)) || list(form.users).includes(u.user_id));
  });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api<{ doc_id: string; chunks: number }>("/documents", {
        method: "POST", apiKey: user.api_key,
        body: { doc_id: form.doc_id.trim(), title: form.title.trim(), text: form.text, classification: form.classification, allowed_roles: list(form.roles), allowed_users: list(form.users) },
      });
      toast("success", `Indexed ${r.doc_id}`, `${r.chunks} chunk(s) into tenant ${user.tenant_id}. It's now in the access matrix.`);
      setForm((f) => ({ ...f, doc_id: "", title: "", text: "" }));
      onIndexed();
    } catch (err) {
      toast("error", "Server refused", (err as Error).message);
    } finally { setBusy(false); }
  };

  return (
    <div className="mx-auto max-w-7xl p-6">
      <PageHeader title="Documents" description={<>Index a document with access metadata into tenant <Badge tone="accent">{user.tenant_id}</Badge>. Every chunk inherits the ACL.</>} />
      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <Card className="p-6">
          {!isAdmin && (
            <div className="mb-5 flex gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
              <ShieldAlert className="size-5 shrink-0" />
              <div><b>{user.user_id}</b> isn&apos;t an <b>admin</b>, so the server will reject this. Try it anyway to see the 403, or switch to <b>frank</b>.</div>
            </div>
          )}
          <form onSubmit={submit} className="space-y-5">
            <div className="grid gap-5 sm:grid-cols-2">
              <Field label="Document ID" hint="lowercase, digits, - or _">
                <input className={inputCls} required value={form.doc_id} onChange={set("doc_id")} placeholder="dog-policy" pattern="[a-z0-9][a-z0-9_\-]*" />
              </Field>
              <Field label="Title"><input className={inputCls} required value={form.title} onChange={set("title")} placeholder="Office Dog Policy" /></Field>
            </div>
            <Field label="Classification" hint={`your clearance: ${user.clearance}`}>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {CLASS_LEVELS.map((c) => {
                  const tooHigh = CLASS_LEVELS.indexOf(c) > CLASS_LEVELS.indexOf(user.clearance);
                  return (
                    <label key={c} className={cn("flex cursor-pointer items-center justify-center rounded-lg py-2 ring-1 ring-inset transition",
                      form.classification === c ? "bg-indigo-50 ring-2 ring-indigo-500 dark:bg-indigo-500/10" : "ring-zinc-200 hover:bg-zinc-50 dark:ring-zinc-800 dark:hover:bg-zinc-800")}
                      title={tooHigh ? "Above your clearance: the server will refuse" : undefined}>
                      <input type="radio" className="sr-only" name="cls" value={c} checked={form.classification === c} onChange={set("classification")} />
                      <ClassBadge value={c} />{tooHigh && <Lock className="ml-1 size-3 text-zinc-400" />}
                    </label>
                  );
                })}
              </div>
            </Field>
            <div className="grid gap-5 sm:grid-cols-2">
              <Field label="Allowed roles" hint="comma-separated · * = everyone"><input className={inputCls} value={form.roles} onChange={set("roles")} /></Field>
              <Field label="Allowed users" hint="optional explicit grants"><input className={inputCls} value={form.users} onChange={set("users")} placeholder="alice" /></Field>
            </div>
            <Field label="Content"><textarea className={cn(inputCls, "min-h-40")} required value={form.text} onChange={set("text")} placeholder="Dogs are welcome in the office on Fridays…" /></Field>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-zinc-100 pt-5 dark:border-zinc-800">
              <div className="flex flex-wrap items-center gap-1.5 text-xs text-zinc-500">
                Will be readable by:
                {willSee.length ? willSee.map((u) => <Badge key={uid(u)}>{u.user_id}</Badge>) : <span className="text-rose-600">nobody</span>}
              </div>
              <Button variant="primary" loading={busy}><Upload className="size-4" />Index document</Button>
            </div>
          </form>
        </Card>

        <Card className="h-fit">
          <div className="border-b border-zinc-100 px-4 py-3 text-sm font-semibold dark:border-zinc-800">Indexed in {user.tenant_id} <span className="font-normal text-zinc-400">({docs.length})</span></div>
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {docs.map((d) => (
              <li key={d.doc_id} className="px-4 py-3">
                <div className="flex items-center gap-2"><FileText className="size-4 text-zinc-400" /><span className="truncate text-sm font-medium">{d.title}</span><ClassBadge value={d.classification} className="ml-auto" /></div>
                <div className="mt-1.5 flex flex-wrap gap-1 pl-6">
                  {d.allowed_roles.map((r) => <Badge key={r}>{r === "*" ? "any role" : r}</Badge>)}
                  {d.allowed_users.map((x) => <Badge key={x} tone="accent">user: {x}</Badge>)}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 flex items-baseline justify-between text-sm font-medium">{label}{hint && <span className="text-xs font-normal text-zinc-400">{hint}</span>}</span>
      {children}
    </label>
  );
}
