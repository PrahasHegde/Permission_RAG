import { FilePlus2, Grid3x3, KeyRound, LockKeyhole, MessageSquare, Moon, ScrollText, Sun, Users } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, uid, type Health, type Matrix, type User } from "./api";
import { ProviderCard, ProviderPill } from "./components/ProviderStatus";
import { useToast } from "./components/toast";
import { Button, Card, cn, EmptyState, inputCls } from "./components/ui";
import { UserSwitcher } from "./components/UserSwitcher";
import { AuditView } from "./views/AuditView";
import { ChatView, type ChatMessage } from "./views/ChatView";
import { CompareView } from "./views/CompareView";
import { DocumentsView } from "./views/DocumentsView";
import { MatrixView } from "./views/MatrixView";

type Tab = "chat" | "compare" | "matrix" | "audit" | "documents";

const NAV: { id: Tab; label: string; icon: typeof MessageSquare; hint: string }[] = [
  { id: "chat", label: "Chat", icon: MessageSquare, hint: "Ask as the selected user" },
  { id: "compare", label: "Compare users", icon: Users, hint: "Same question, every user" },
  { id: "matrix", label: "Access matrix", icon: Grid3x3, hint: "Who can read what" },
  { id: "audit", label: "Audit log", icon: ScrollText, hint: "Hash-chained, tenant-scoped" },
  { id: "documents", label: "Documents", icon: FilePlus2, hint: "Index with an ACL" },
];

export default function App() {
  const toast = useToast();
  const [tab, setTab] = useState<Tab>(() => (location.hash.slice(1) as Tab) || "chat");
  const [health, setHealth] = useState<Health | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [current, setCurrent] = useState<User | null>(null);
  const [matrix, setMatrix] = useState<Matrix | null>(null);
  const [demoOff, setDemoOff] = useState(false);
  const [threads, setThreads] = useState<Record<string, ChatMessage[]>>({});
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));

  useEffect(() => { location.hash = tab; }, [tab]);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("prag-theme", dark ? "dark" : "light");
  }, [dark]);

  const loadHealth = useCallback(() => api<Health>("/health").then(setHealth).catch(() => setHealth(null)), []);
  const loadMatrix = useCallback(() => api<Matrix>("/demo/matrix").then(setMatrix).catch(() => {}), []);

  useEffect(() => {
    loadHealth();
    const t = setInterval(loadHealth, 30_000);
    api<User[]>("/demo/users")
      .then((us) => {
        setUsers(us);
        const saved = localStorage.getItem("prag-user");
        setCurrent(us.find((u) => uid(u) === saved) ?? us.find((u) => u.user_id === "dave") ?? us[0] ?? null);
        loadMatrix();
      })
      .catch(() => setDemoOff(true));
    return () => clearInterval(t);
  }, [loadHealth, loadMatrix]);

  const selectUser = (u: User) => {
    setCurrent(u);
    localStorage.setItem("prag-user", uid(u));
  };

  const setThread = (key: string, fn: (msgs: ChatMessage[]) => ChatMessage[]) =>
    setThreads((t) => ({ ...t, [key]: fn(t[key] ?? []) }));

  return (
    <div className="flex h-full">
      {/* Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-zinc-200 bg-white lg:flex dark:border-zinc-800 dark:bg-zinc-900/50">
        <div className="flex h-16 items-center gap-2.5 border-b border-zinc-200 px-5 dark:border-zinc-800">
          <div className="flex size-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm">
            <LockKeyhole className="size-4" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold">Permission RAG</div>
            <div className="text-[11px] text-zinc-500">multi-tenant · audited</div>
          </div>
        </div>
        <nav className="flex-1 space-y-0.5 p-3">
          {NAV.map(({ id, label, icon: Icon, hint }) => (
            <button key={id} onClick={() => setTab(id)}
              className={cn("group flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm transition",
                tab === id ? "bg-zinc-100 font-medium text-zinc-900 dark:bg-zinc-800 dark:text-white"
                  : "text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800/60 dark:hover:text-zinc-100")}>
              <Icon className={cn("size-4", tab === id ? "text-indigo-600 dark:text-indigo-400" : "text-zinc-400")} />
              <div className="min-w-0">
                <div>{label}</div>
                <div className="truncate text-[11px] font-normal text-zinc-400">{hint}</div>
              </div>
            </button>
          ))}
        </nav>
        <div className="p-3"><ProviderCard health={health} /></div>
      </aside>

      {/* Main */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center gap-3 border-b border-zinc-200 bg-white/80 px-4 backdrop-blur sm:px-6 dark:border-zinc-800 dark:bg-zinc-950/80">
          <div className="flex gap-1 lg:hidden">
            {NAV.map(({ id, icon: Icon, label }) => (
              <button key={id} onClick={() => setTab(id)} title={label}
                className={cn("rounded-lg p-2", tab === id ? "bg-zinc-100 text-indigo-600 dark:bg-zinc-800" : "text-zinc-500")}>
                <Icon className="size-4" />
              </button>
            ))}
          </div>
          <div className="hidden text-sm font-medium text-zinc-500 lg:block">{NAV.find((n) => n.id === tab)?.label}</div>
          <div className="flex-1" />
          <ProviderPill health={health} />
          <button onClick={() => setDark((d) => !d)} className="rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800" aria-label="Toggle theme">
            {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
          </button>
          {!demoOff && <UserSwitcher users={users} current={current} onChange={selectUser} />}
        </header>

        <main className="min-h-0 flex-1 overflow-y-auto">
          {demoOff ? (
            <ManualKey onUser={(u) => { setUsers([u]); setCurrent(u); setDemoOff(false); }} />
          ) : !current ? null : (
            <>
              {tab === "chat" && (
                <ChatView user={current} matrix={matrix} health={health}
                  messages={threads[uid(current)] ?? []} setMessages={(fn) => setThread(uid(current), fn)} />
              )}
              {tab === "compare" && <CompareView users={users} health={health} />}
              {tab === "matrix" && <MatrixView matrix={matrix} current={current} onSelectUser={(u) => { const full = users.find((x) => uid(x) === uid(u)); if (full) { selectUser(full); toast("info", `Now acting as ${u.user_id}`); } }} onRefresh={loadMatrix} />}
              {tab === "audit" && <AuditView user={current} users={users} onSwitch={selectUser} />}
              {tab === "documents" && <DocumentsView user={current} matrix={matrix} onIndexed={loadMatrix} />}
            </>
          )}
        </main>
      </div>
    </div>
  );
}

/** Shown when the server isn't in demo mode: authenticate with a raw API key. */
function ManualKey({ onUser }: { onUser: (u: User) => void }) {
  const [key, setKey] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true); setErr(null);
    try {
      const me = await api<User>("/me", { apiKey: key.trim() });
      onUser({ ...me, api_key: key.trim() });
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="mx-auto max-w-md p-6 pt-20">
      <Card className="p-2">
        <EmptyState icon={<KeyRound className="size-5" />} title="Sign in with an API key">
          Demo mode is off, so the user list isn&apos;t exposed. Start with <code>start.bat</code> for demo mode, or paste a key.
        </EmptyState>
        <form className="flex gap-2 px-4 pb-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <input className={inputCls} type="password" placeholder="X-API-Key" value={key} onChange={(e) => setKey(e.target.value)} />
          <Button variant="primary" loading={busy}>Continue</Button>
        </form>
        {err && <p className="px-4 pb-4 text-sm text-rose-600">{err}</p>}
      </Card>
    </div>
  );
}
