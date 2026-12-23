import { LockKeyhole, LogIn } from "lucide-react";
import { useEffect, useState } from "react";
import { api, uid, type Health, type Profile, type User } from "../api";
import { Avatar, Button, Card, ClassBadge, Field, inputCls, Spinner } from "../components/ui";

export function LoginView({ onSignedIn }: { onSignedIn: (p: Profile) => void }) {
  const [form, setForm] = useState({ tenant_id: localStorage.getItem("prag-org") ?? "", user_id: "", password: "" });
  const [err, setErr] = useState<string | null>(() => new URLSearchParams(location.search).get("sso_error"));
  const [methods, setMethods] = useState<{ sso: string | null; password: boolean }>({ sso: null, password: true });
  const [busy, setBusy] = useState(false);
  const [personas, setPersonas] = useState<User[]>([]);
  const [publicDemo, setPublicDemo] = useState<boolean | null>(null); // null = still checking
  const [down, setDown] = useState<string | null>(null); // why the server can't be used
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setDown(null);
    api<Health>("/health").then((h) => {
      setPublicDemo(h.public_demo);
      if (h.demo_mode) api<User[]>("/demo/users").then(setPersonas).catch((e) => setErr((e as Error).message));
    }).catch((e) => setDown((e as Error).message));
  }, [attempt]);

  const org = form.tenant_id.trim();
  useEffect(() => { if (location.search) history.replaceState(null, "", "/"); }, []);
  useEffect(() => {
    let stale = false;
    const t = setTimeout(() => { if (org) api<typeof methods>(`/auth/methods?tenant=${encodeURIComponent(org)}`).then((m) => { if (!stale) setMethods(m); }).catch(() => {}); }, 300);
    return () => { stale = true; clearTimeout(t); };
  }, [org]);

  const signIn = async (path: string, body: object) => {
    setBusy(true); setErr(null);
    try { onSignedIn(await api<Profile>(path, { method: "POST", body })); }
    catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <div className="flex min-h-full items-center justify-center p-6">
      <div className={`w-full ${publicDemo ? "max-w-xl" : "max-w-lg"}`}>
        <div className="mb-6 text-center">
          <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-2xl bg-brand-600 text-white shadow-lg shadow-brand-500/20"><LockKeyhole className="size-5" /></div>
          <h1 className="text-xl font-semibold tracking-tight">{publicDemo ? "Try Permission RAG" : "Sign in to Permission RAG"}</h1>
          <p className="mt-1 text-sm text-zinc-500">Answers come only from documents you&apos;re allowed to read.</p>
        </div>
        {publicDemo === false && <Card className="p-6">
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); localStorage.setItem("prag-org", form.tenant_id.trim()); signIn("/auth/login", { ...form, tenant_id: form.tenant_id.trim(), user_id: form.user_id.trim() }); }}>
            <Field label="Organization"><input className={inputCls} required value={form.tenant_id} onChange={set("tenant_id")} autoComplete="organization" placeholder="acme" /></Field>
            {methods.sso && <a href={`/auth/sso/start?tenant=${encodeURIComponent(org)}`} onClick={() => localStorage.setItem("prag-org", org)} className="flex h-9 items-center justify-center gap-2 rounded-lg bg-brand-600 text-sm font-medium text-white hover:bg-brand-500"><LogIn className="size-4" />{methods.sso}</a>}
            {methods.sso && methods.password && <p className="text-center text-xs text-zinc-500">or use a password</p>}
            {methods.password && <><Field label="Username"><input className={inputCls} required value={form.user_id} onChange={set("user_id")} autoComplete="username" /></Field>
            <Field label="Password"><input className={inputCls} required type="password" value={form.password} onChange={set("password")} autoComplete="current-password" /></Field></>}
            {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
            {methods.password && <Button variant={methods.sso ? "secondary" : "primary"} loading={busy} className="w-full">Sign in</Button>}
          </form>
        </Card>}
        {down && <Card className="p-6 text-center">
          <h2 role="alert" className="text-sm font-semibold">The server isn&apos;t ready</h2>
          <p className="mt-2 text-sm text-zinc-500">{down}</p>
          <Button variant="secondary" className="mt-4" onClick={() => setAttempt((n) => n + 1)}>Try again</Button>
        </Card>}
        {publicDemo === null && !down && <div className="flex justify-center"><Spinner className="size-6" /></div>}
        {publicDemo && err && <p role="alert" className="text-center text-sm text-rose-600 dark:text-rose-400">{err}</p>}
        {personas.length > 0 && (
          <Card className="mt-4 p-4">
            <p className="mb-3 text-sm">{publicDemo ? <span className="text-zinc-500">Choose who you are. Each person can read different documents, so the same question gets different answers.</span> : <><b>Demo mode:</b> <span className="text-zinc-500">continue as a sample user, no password needed.</span></>}</p>
            <div className="grid gap-1.5 sm:grid-cols-2">
              {personas.map((u) => (
                <button key={uid(u)} disabled={busy} onClick={() => signIn("/demo/login", { tenant_id: u.tenant_id, user_id: u.user_id })}
                  className="flex items-center gap-2.5 rounded-lg p-2 text-left ring-1 ring-zinc-200 transition ring-inset hover:bg-zinc-50 dark:ring-zinc-800 dark:hover:bg-zinc-800">
                  <Avatar user={u} size="sm" />
                  <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{u.user_id} <span className="font-normal text-zinc-400">@{u.tenant_id}</span></span><span className="block truncate text-xs text-zinc-500">{u.roles.join(", ")}</span></span>
                  <ClassBadge value={u.clearance} />
                </button>
              ))}
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}
