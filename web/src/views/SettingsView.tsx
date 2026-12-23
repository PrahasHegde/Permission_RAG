import { KeyRound, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate, type Profile } from "../api";
import { useToast } from "../components/toast";
import { Badge, Button, Card, ClassBadge, Confirm, Dialog, Field, inputCls, PageHeader, RoleBadges, SecretOnce } from "../components/ui";

interface Key { id: string; name: string; prefix: string; created_at: string; last_used_at: string | null }

export function PasswordForm({ profile, onDone }: { profile: Profile; onDone: () => void }) {
  const [f, setF] = useState({ current: "", next: "", again: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF((x) => ({ ...x, [k]: e.target.value }));
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (f.next !== f.again) return setErr("The new passwords don't match.");
    setBusy(true); setErr(null);
    try {
      await api("/auth/password", { method: "POST", body: { current_password: f.current, new_password: f.next } });
      setF({ current: "", next: "", again: "" });
      onDone();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <input type="hidden" autoComplete="username" value={profile.user_id} readOnly />
      {profile.has_password && <Field label="Current password"><input className={inputCls} type="password" required autoComplete="current-password" value={f.current} onChange={set("current")} /></Field>}
      <Field label="New password" hint="at least 10 characters"><input className={inputCls} type="password" required minLength={10} autoComplete="new-password" value={f.next} onChange={set("next")} /></Field>
      <Field label="Repeat new password"><input className={inputCls} type="password" required autoComplete="new-password" value={f.again} onChange={set("again")} /></Field>
      {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
      <Button variant="primary" loading={busy}>{profile.has_password ? "Change password" : "Set password"}</Button>
    </form>
  );
}

export function SettingsView({ profile, onProfile, onWiped }: { profile: Profile; onProfile: () => void; onWiped: () => void }) {
  const toast = useToast();
  const [keys, setKeys] = useState<Key[]>([]);
  const [name, setName] = useState("");
  const [created, setCreated] = useState<string | null>(null);
  const [wiping, setWiping] = useState(false);
  const wipe = async () => {
    setWiping(false);
    try { await api("/conversations", { method: "DELETE" }); toast("success", "Conversations deleted"); onWiped(); }
    catch (x) { toast("error", "Couldn't delete them", (x as Error).message); }
  };
  const load = useCallback(() => { api<Key[]>("/auth/api-keys").then(setKeys).catch((e) => toast("error", "Couldn't load API keys", e.message)); }, [toast]);
  useEffect(load, [load]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setCreated((await api<{ api_key: string }>("/auth/api-keys", { method: "POST", body: { name: name.trim() } })).api_key);
      setName(""); load();
    } catch (x) { toast("error", "Couldn't create the key", (x as Error).message); }
  };
  const revoke = async (k: Key) => {
    try { await api(`/auth/api-keys/${k.id}`, { method: "DELETE" }); toast("success", `Revoked “${k.name}”`); load(); }
    catch (x) { toast("error", "Couldn't revoke the key", (x as Error).message); }
  };

  return (
    <div className="mx-auto max-w-3xl p-6">
      <PageHeader title="Settings" description="Your account, password and API keys." />
      <Card className="mb-6 p-5">
        <div className="text-sm font-semibold">{profile.display_name} <span className="font-normal text-zinc-400">{profile.user_id}@{profile.tenant_id}</span></div>
        <div className="mt-2 flex flex-wrap gap-1.5"><RoleBadges roles={profile.roles} /><ClassBadge value={profile.clearance} /></div>
        <p className="mt-2 text-xs text-zinc-500">Only an admin can change your roles and clearance.</p>
      </Card>
      {!profile.sso && <Card className="mb-6 p-5">
        <h2 className="mb-1 text-sm font-semibold">Password</h2>
        <p className="mb-4 text-xs text-zinc-500">Changing it signs you out on every other device.</p>
        <div className="max-w-sm"><PasswordForm profile={profile} onDone={() => { toast("success", "Password saved"); onProfile(); }} /></div>
      </Card>}
      <Card className="p-5">
        <h2 className="mb-1 text-sm font-semibold">API keys</h2>
        <p className="mb-4 text-xs text-zinc-500">Send one as the <code>X-API-Key</code> header. A key has exactly your permissions, and changes with them.</p>
        <form onSubmit={create} className="mb-4 flex gap-2">
          <input className={inputCls} required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} placeholder="What is it for?" aria-label="Key name" />
          <Button variant="primary" className="shrink-0"><KeyRound className="size-4" />Create key</Button>
        </form>
        <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {keys.map((k) => (
            <li key={k.id} className="flex items-center gap-3 py-2.5 text-sm">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 font-medium"><span className="truncate">{k.name}</span><Badge className="font-mono">{k.prefix}…</Badge></div>
                <div className="text-xs text-zinc-500">created {fmtDate(k.created_at)} · {k.last_used_at ? `last used ${fmtDate(k.last_used_at)}` : "never used"}</div>
              </div>
              <Button size="sm" variant="ghost" onClick={() => revoke(k)}><Trash2 className="size-3.5" />Revoke</Button>
            </li>
          ))}
          {!keys.length && <li className="py-2 text-sm text-zinc-400">No API keys</li>}
        </ul>
      </Card>
      <Card className="mt-6 p-5">
        <h2 className="mb-1 text-sm font-semibold">Your data</h2>
        <p className="mb-4 text-xs text-zinc-500">Download your profile, conversations and requests, or delete your conversations. The audit log is kept by your organization and isn&apos;t affected.</p>
        <div className="flex flex-wrap gap-2">
          <a href="/me/export" download className="inline-flex h-9 items-center rounded-lg px-3.5 text-sm font-medium ring-1 ring-zinc-200 ring-inset hover:bg-zinc-50 dark:ring-zinc-800 dark:hover:bg-zinc-800">Download my data</a>
          <Button onClick={() => setWiping(true)}>Delete all conversations</Button>
        </div>
      </Card>
      {wiping && <Confirm title="Delete all your conversations?" action="Delete all" onClose={() => setWiping(false)} onConfirm={wipe}>This can&apos;t be undone. Links you shared will stop working.</Confirm>}
      {created && <Dialog title="Your new API key" onClose={() => setCreated(null)}><SecretOnce value={created}>Copy this key now and store it somewhere safe.</SecretOnce></Dialog>}
    </div>
  );
}
