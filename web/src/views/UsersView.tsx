import { KeyRound, Pencil, UserPlus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, CLASS_LEVELS, level, type Classification, type Profile } from "../api";
import { useToast } from "../components/toast";
import { Avatar, Badge, Button, Card, ClassBadge, cn, Confirm, Dialog, Field, inputCls, PageHeader, RoleBadges, SecretOnce, Spinner, splitList } from "../components/ui";

export function UsersView({ me, onChanged }: { me: Profile; onChanged: () => void }) {
  const toast = useToast();
  const [users, setUsers] = useState<Profile[] | null>(null);
  const [editing, setEditing] = useState<Profile | "new" | null>(null);
  const [resetting, setResetting] = useState<Profile | null>(null);
  const [secret, setSecret] = useState<{ user: string; password: string } | null>(null);
  const load = useCallback(() => { api<Profile[]>("/users").then(setUsers).catch((e) => toast("error", "Couldn't load users", e.message)); }, [toast]);
  useEffect(load, [load]);
  const saved = () => { setEditing(null); load(); onChanged(); };

  const reset = async (u: Profile) => {
    setResetting(null);
    try { setSecret({ user: u.user_id, password: (await api<{ temporary_password: string }>(`/users/${u.user_id}/reset-password`, { method: "POST" })).temporary_password }); }
    catch (e) { toast("error", "Couldn't reset the password", (e as Error).message); }
  };

  return (
    <div className="mx-auto max-w-5xl p-6">
      <PageHeader title="Users" description={<>Accounts in <b>{me.tenant_id}</b>. Changes to roles and clearance apply at once, even to open sessions.</>}
        actions={<Button variant="primary" onClick={() => setEditing("new")}><UserPlus className="size-4" />Add user</Button>} />
      <Card className="overflow-x-auto">
        {!users ? <div className="flex justify-center p-12"><Spinner className="size-6" /></div> : (
          <table className="w-full text-sm">
            <thead className="border-b border-zinc-200 text-left text-xs text-zinc-500 dark:border-zinc-800">
              <tr>{["User", "Roles", "Clearance", "Status", ""].map((h) => <th key={h} className="px-4 py-3 font-semibold">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
              {users.map((u) => {
                const outranks = level(u.clearance) > level(me.clearance);
                return (
                  <tr key={u.user_id} className={cn(!u.active && "opacity-60")}>
                    <td className="px-4 py-3"><div className="flex items-center gap-3"><Avatar user={u} /><div><div className="font-medium">{u.display_name}{u.user_id === me.user_id && <span className="font-normal text-zinc-400"> (you)</span>}</div><div className="text-xs text-zinc-500">{u.user_id}</div></div></div></td>
                    <td className="px-4 py-3"><div className="flex flex-wrap gap-1"><RoleBadges roles={u.roles} /></div></td>
                    <td className="px-4 py-3"><ClassBadge value={u.clearance} /></td>
                    <td className="px-4 py-3">{!u.active ? <Badge tone="danger">disabled</Badge> : u.must_change_password ? <Badge tone="warn">temporary password</Badge> : u.sso ? <Badge tone="accent">single sign-on</Badge> : !u.has_password ? <Badge>no password</Badge> : <Badge tone="success">active</Badge>}</td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      {outranks ? <span className="text-xs text-zinc-400">above your clearance</span> : <>
                        {u.user_id !== me.user_id && u.active && !u.sso && <Button size="sm" variant="ghost" onClick={() => setResetting(u)}><KeyRound className="size-3.5" />Reset password</Button>}
                        <Button size="sm" variant="ghost" onClick={() => setEditing(u)}><Pencil className="size-3.5" />Edit</Button>
                      </>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
      {editing && <UserForm me={me} user={editing === "new" ? null : editing} onClose={() => setEditing(null)}
        onSaved={(password, id) => { saved(); if (password) setSecret({ user: id, password }); else toast("success", `Saved ${id}`); }} />}
      {resetting && <Confirm title={`Reset ${resetting.user_id}'s password?`} action="Reset password" onClose={() => setResetting(null)} onConfirm={() => reset(resetting)}>
        They&apos;ll be signed out everywhere and get a temporary password. Their API keys keep working.</Confirm>}
      {secret && <Dialog title={`Temporary password for ${secret.user}`} onClose={() => setSecret(null)}><SecretOnce value={secret.password}>Give this to <b>{secret.user}</b>. They have to choose their own password when they first sign in.</SecretOnce></Dialog>}
    </div>
  );
}

function UserForm({ me, user, onClose, onSaved }: { me: Profile; user: Profile | null; onClose: () => void; onSaved: (password: string | null, id: string) => void }) {
  const self = user?.user_id === me.user_id;
  const [f, setF] = useState({ user_id: user?.user_id ?? "", display_name: user?.display_name ?? "", roles: user?.roles.join(", ") ?? "", clearance: user?.clearance ?? ("internal" as Classification), active: user?.active ?? true });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    const body = { display_name: f.display_name.trim(), roles: splitList(f.roles), clearance: f.clearance };
    try {
      if (user) {
        await api(`/users/${user.user_id}`, { method: "PATCH", body: self ? { display_name: body.display_name } : { ...body, active: f.active } });
        onSaved(null, user.user_id);
      } else {
        const r = await api<{ temporary_password: string }>("/users", { method: "POST", body: { ...body, user_id: f.user_id.trim() } });
        onSaved(r.temporary_password, f.user_id.trim());
      }
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <Dialog title={user ? `Edit ${user.user_id}` : "Add a user"} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        {!user && <Field label="Username" hint="lowercase, digits, - or _"><input className={inputCls} required pattern="[a-z0-9][a-z0-9_\-]*" maxLength={63} value={f.user_id} onChange={(e) => setF({ ...f, user_id: e.target.value })} /></Field>}
        <Field label="Full name"><input className={inputCls} required={!!user} maxLength={100} value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></Field>
        {user?.sso && <p className="text-xs text-zinc-500">This person uses single sign-on. Roles and clearance are set again from their groups at every sign-in.</p>}
        {self ? <p className="text-xs text-zinc-500">Another admin has to change your own roles, clearance or status.</p> : <>
          <Field label="Roles" hint="comma-separated; admin and auditor unlock pages"><input className={inputCls} required value={f.roles} onChange={(e) => setF({ ...f, roles: e.target.value })} placeholder="engineer" /></Field>
          <Field label="Clearance">
            <select className={inputCls} value={f.clearance} onChange={(e) => setF({ ...f, clearance: e.target.value as Classification })}>
              {CLASS_LEVELS.filter((c) => level(c) <= level(me.clearance)).map((c) => <option key={c}>{c}</option>)}
            </select>
          </Field>
          {user && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.active} onChange={(e) => setF({ ...f, active: e.target.checked })} />Account is active</label>}
        </>}
        {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
        <div className="flex justify-end gap-2"><Button type="button" onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy}>{user ? "Save" : "Add user"}</Button></div>
      </form>
    </Dialog>
  );
}
