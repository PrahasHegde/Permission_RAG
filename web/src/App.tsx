import { BarChart3, Building2, ChevronsUpDown, Grid3x3, Inbox, Library, LockKeyhole, LogOut, Menu, MessageSquare, Moon, Pencil, ScanSearch, ScrollText, Search, Settings, SquarePen, Sun, Trash2, UserCog, Users, X, type LucideIcon } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, isAdmin, isAuditor, SIGNED_OUT, uid, type AccessRequest, type Conversation, type Health, type LibraryDoc, type Matrix, type Profile, type User, type Workspace } from "./api";
import { CommandPalette, type Command } from "./components/CommandPalette";
import { ProviderCard, ProviderPill } from "./components/ProviderStatus";
import { useToast } from "./components/toast";
import { Avatar, Button, Card, cn, Confirm, Dialog, IconButton, inputCls, Skeleton, Spinner } from "./components/ui";
import { UserSwitcher } from "./components/UserSwitcher";
import { ChatView } from "./views/ChatView";
import { LoginView } from "./views/LoginView";

// Everything but chat loads on first use.
const AnalyticsView = lazy(() => import("./views/AnalyticsView").then((m) => ({ default: m.AnalyticsView })));
const AuditView = lazy(() => import("./views/AuditView").then((m) => ({ default: m.AuditView })));
const CompareView = lazy(() => import("./views/CompareView").then((m) => ({ default: m.CompareView })));
const DocumentsView = lazy(() => import("./views/DocumentsView").then((m) => ({ default: m.DocumentsView })));
const DocDrawer = lazy(() => import("./views/DocumentsView").then((m) => ({ default: m.DocDrawer })));
const ExposureView = lazy(() => import("./views/ExposureView").then((m) => ({ default: m.ExposureView })));
const MatrixView = lazy(() => import("./views/MatrixView").then((m) => ({ default: m.MatrixView })));
const RequestsView = lazy(() => import("./views/RequestsView").then((m) => ({ default: m.RequestsView })));
const SettingsView = lazy(() => import("./views/SettingsView").then((m) => ({ default: m.SettingsView })));
const PasswordForm = lazy(() => import("./views/SettingsView").then((m) => ({ default: m.PasswordForm })));
const SharedView = lazy(() => import("./views/SharedView").then((m) => ({ default: m.SharedView })));
const UsersView = lazy(() => import("./views/UsersView").then((m) => ({ default: m.UsersView })));
const WorkspaceView = lazy(() => import("./views/WorkspaceView").then((m) => ({ default: m.WorkspaceView })));

type Page = "library" | "requests" | "compare" | "matrix" | "users" | "exposure" | "analytics" | "audit" | "workspace" | "settings";
type Tab = Page | "chat" | "shared";

/** `show` only tidies the menu. The server enforces every permission itself. */
const NAV: { id: Page; label: string; icon: LucideIcon; group: "" | "Manage"; show: (me: Profile, demo: boolean) => boolean }[] = [
  { id: "library", label: "Library", icon: Library, group: "", show: () => true },
  { id: "requests", label: "Access requests", icon: Inbox, group: "", show: () => true },
  { id: "compare", label: "Compare users", icon: Users, group: "", show: (_, demo) => demo },
  { id: "users", label: "Users", icon: UserCog, group: "Manage", show: isAdmin },
  { id: "matrix", label: "Access matrix", icon: Grid3x3, group: "Manage", show: (me, demo) => demo || isAdmin(me) },
  { id: "exposure", label: "Exposure", icon: ScanSearch, group: "Manage", show: isAdmin },
  { id: "analytics", label: "Analytics", icon: BarChart3, group: "Manage", show: isAuditor },
  { id: "audit", label: "Audit log", icon: ScrollText, group: "Manage", show: (me, demo) => demo || isAuditor(me) },
  { id: "workspace", label: "Workspace", icon: Building2, group: "Manage", show: isAdmin },
];
const DEFAULTS: Workspace = { name: "", accent: "indigo", welcome: "", notice: "", suggestions: [], masking: "off", retention_days: 0 };

/** #chat, #chat/<conversation id>, #shared/<id>, #library, ... */
function useRoute(): [Tab, string | null, (hash: string) => void] {
  const [hash, setHash] = useState(location.hash.slice(1));
  useEffect(() => {
    const read = () => setHash(location.hash.slice(1));
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);
  const [tab, id] = hash.split("/");
  const known = NAV.some((n) => n.id === tab) || tab === "settings" || (tab === "shared" && id);
  return [known ? (tab as Tab) : "chat", id || null, (h) => { location.hash = h; }];
}

export default function App() {
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined); // undefined = still checking
  const refresh = useCallback(() => api<Profile>("/me").then(setProfile).catch(() => setProfile(null)), []);
  useEffect(() => {
    refresh();
    const out = () => setProfile(null);
    window.addEventListener(SIGNED_OUT, out);
    return () => window.removeEventListener(SIGNED_OUT, out);
  }, [refresh]);

  if (profile === undefined) return <div className="flex h-full items-center justify-center"><Spinner className="size-6" /></div>;
  if (profile === null) return <LoginView onSignedIn={setProfile} />;
  if (profile.must_change_password) {
    return (
      <div className="flex min-h-full items-center justify-center p-6">
        <Card className="w-full max-w-md p-6">
          <h1 className="font-semibold">Choose your own password</h1>
          <p className="mt-1 mb-5 text-sm text-zinc-500">You signed in with a temporary password. Replace it to continue.</p>
          <Suspense fallback={<Skeleton rows={3} />}><PasswordForm profile={profile} onDone={refresh} /></Suspense>
        </Card>
      </div>
    );
  }
  // The key remounts everything when the user changes, so nothing of one user's data can linger for the next.
  return <Shell key={uid(profile)} me={profile} onProfile={refresh} onSwitch={setProfile} />;
}

function Shell({ me, onProfile, onSwitch }: { me: Profile; onProfile: () => void; onSwitch: (p: Profile | null) => void }) {
  const toast = useToast();
  const [tab, routeId, go] = useRoute();
  const [health, setHealth] = useState<Health | null | undefined>(undefined); // undefined = still checking
  const [workspace, setWorkspace] = useState<Workspace>(DEFAULTS);
  const [docs, setDocs] = useState<LibraryDoc[] | null>(null);
  const [matrix, setMatrix] = useState<Matrix | null>(null);
  const [personas, setPersonas] = useState<User[]>([]);
  const [pending, setPending] = useState(0);
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [palette, setPalette] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [incoming, setIncoming] = useState<{ id: number; q: string } | null>(null);
  const demo = !!health?.demo_mode;
  const admin = isAdmin(me);

  // Only the chat route carries a conversation ID, so remember it while another page is open.
  const [lastConv, setLastConv] = useState(tab === "chat" ? routeId : null);
  if (tab === "chat" && lastConv !== routeId) setLastConv(routeId);
  const convId = tab === "chat" ? routeId : lastConv;

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("prag-theme", dark ? "dark" : "light");
  }, [dark]);
  useEffect(() => {
    document.documentElement.dataset.accent = workspace.accent;
    document.title = workspace.name || "Permission RAG";
  }, [workspace]);
  useEffect(() => { api<Workspace>("/workspace").then(setWorkspace).catch(() => {}); }, []);
  useEffect(() => {
    const load = () => api<Health>("/health").then(setHealth).catch(() => setHealth(null));
    load();
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, []);
  const loadDocs = useCallback(() => {
    api<LibraryDoc[]>("/documents").then(setDocs).catch((e) => toast("error", "Couldn't load documents", e.message));
    if (demo || admin) api<Matrix>(demo ? "/demo/matrix" : "/access/matrix").then(setMatrix).catch(() => {});
  }, [demo, admin, toast]);
  useEffect(loadDocs, [loadDocs]);
  useEffect(() => { if (demo) api<User[]>("/demo/users").then(setPersonas).catch(() => {}); }, [demo]);
  const loadPending = useCallback(() => { if (admin) api<AccessRequest[]>("/access-requests").then((r) => setPending(r.filter((x) => x.status === "pending" && x.user_id !== me.user_id).length)).catch(() => {}); }, [admin, me.user_id]);
  useEffect(loadPending, [loadPending, tab]);
  const loadConvs = useCallback(() => { api<Conversation[]>("/conversations").then(setConvs).catch(() => {}); }, []);
  useEffect(loadConvs, [loadConvs]);

  // Reads the address at call time: the user may have moved to another page since asking.
  const onSaved = (id: string) => { loadConvs(); if (["", "#chat"].includes(location.hash)) go(`chat/${id}`); };
  const open = (hash: string) => { setDrawer(false); go(hash); };

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      if (e.key.toLowerCase() === "k" && !e.shiftKey) { e.preventDefault(); if (!document.querySelector("dialog[open]")) setPalette(true); }
      if (e.key.toLowerCase() === "o" && e.shiftKey) { e.preventDefault(); location.hash = "chat"; }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  const switchTo = async (u: User) => {
    try {
      const p = await api<Profile>("/demo/login", { method: "POST", body: { tenant_id: u.tenant_id, user_id: u.user_id } });
      if (tab === "chat") go("chat"); // the open conversation belongs to the previous user
      onSwitch(p);
    } catch (e) { toast("error", "Couldn't switch user", (e as Error).message); }
  };
  const signOut = () => api("/auth/logout", { method: "POST" }).then(() => { go("chat"); onSwitch(null); }).catch((e) => toast("error", "Couldn't sign out", e.message));
  const nav = NAV.filter((n) => n.show(me, demo));

  const commands = useMemo<Command[]>(() => [
    { id: "new", group: "Actions", label: "New chat", hint: "Ctrl Shift O", icon: SquarePen, run: () => go("chat") },
    { id: "theme", group: "Actions", label: dark ? "Use light theme" : "Use dark theme", icon: dark ? Sun : Moon, run: () => setDark((d) => !d) },
    ...[...nav, { id: "settings" as const, label: "Settings", icon: Settings }].map((n) => ({ id: n.id, group: "Pages", label: n.label, icon: n.icon, run: () => go(n.id) })),
    ...(convs ?? []).map((c) => ({ id: `c-${c.id}`, group: "Conversations", label: c.title, icon: MessageSquare, run: () => go(`chat/${c.id}`) })),
    ...(docs ?? []).map((d) => ({ id: `d-${d.doc_id}`, group: "Documents", label: d.title, hint: d.classification, icon: Library, run: () => setOpenDoc(d.doc_id) })),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `nav` and `go` only depend on the values listed
  ], [dark, convs, docs, demo, me]);

  const title = tab === "chat" ? convs?.find((c) => c.id === convId)?.title ?? "" : tab === "shared" ? "Shared conversation" : tab === "settings" ? "Settings" : NAV.find((n) => n.id === tab)!.label;

  return (
    <div className="flex h-full">
      {drawer && <div className="fixed inset-0 z-30 bg-zinc-950/40 lg:hidden" onClick={() => setDrawer(false)} />}
      <aside className={cn("fixed inset-y-0 left-0 z-40 flex w-72 shrink-0 flex-col border-r border-zinc-200 bg-zinc-100 transition-transform lg:static lg:w-64 lg:translate-x-0 lg:bg-zinc-100/70 dark:border-zinc-800 dark:bg-zinc-900 lg:dark:bg-zinc-900/40", drawer ? "translate-x-0" : "invisible -translate-x-full lg:visible")}>
        <div className="flex h-14 shrink-0 items-center gap-2.5 px-4">
          <div className="flex size-7 items-center justify-center rounded-lg bg-brand-600 text-white"><LockKeyhole className="size-4" /></div>
          <div className="min-w-0 flex-1 truncate text-sm font-semibold">{workspace.name || "Permission RAG"}</div>
          <IconButton label="Close menu" className="lg:hidden" onClick={() => setDrawer(false)}><X className="size-4" /></IconButton>
        </div>
        <div className="space-y-1 px-3 pb-2">
          <button onClick={() => open("chat")} className="flex h-9 w-full items-center gap-2.5 rounded-lg bg-white px-3 text-sm font-medium shadow-xs ring-1 ring-zinc-200 ring-inset hover:ring-zinc-300 dark:bg-zinc-800 dark:ring-zinc-700"><SquarePen className="size-4 text-brand-600 dark:text-brand-400" />New chat</button>
          <button onClick={() => { setDrawer(false); setPalette(true); }} className="flex h-9 w-full items-center gap-2.5 rounded-lg px-3 text-sm text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-zinc-800"><Search className="size-4" />Search<kbd className="ml-auto font-sans text-xs text-zinc-500">Ctrl K</kbd></button>
        </div>
        <nav aria-label="Pages" className="shrink-0 px-3">
          {(["", "Manage"] as const).map((g) => {
            const items = nav.filter((n) => n.group === g);
            return items.length > 0 && <div key={g} className="pb-2">
              {g && <div className="px-3 pt-1 pb-1 text-xs font-medium text-zinc-500">{g}</div>}
              {items.map(({ id, label, icon: Icon }) => (
                <button key={id} onClick={() => open(id)} aria-current={tab === id ? "page" : undefined}
                  className={cn("flex h-8 w-full items-center gap-2.5 rounded-lg px-3 text-left text-sm transition-colors", tab === id ? "bg-zinc-200/80 font-medium dark:bg-zinc-800" : "text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-zinc-800")}>
                  <Icon className={cn("size-4", tab === id && "text-brand-600 dark:text-brand-400")} />{label}
                  {id === "requests" && pending > 0 && <span className="ml-auto rounded-full bg-brand-600 px-1.5 text-[11px] font-medium text-white" title={`${pending} waiting for a decision`}>{pending}</span>}
                </button>
              ))}
            </div>;
          })}
        </nav>
        <ConversationList convs={convs} active={tab === "chat" ? convId : null} onOpen={(id) => open(`chat/${id}`)} onChanged={(gone) => { loadConvs(); if (gone && gone === convId) go("chat"); }} />
        <AccountMenu me={me} dark={dark} onTheme={() => setDark((d) => !d)} onSettings={() => open("settings")} onSignOut={signOut} />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 px-3 sm:px-5">
          <IconButton label="Open menu" className="lg:hidden" onClick={() => setDrawer(true)}><Menu className="size-5" /></IconButton>
          <div className="min-w-0 flex-1 truncate text-sm font-medium text-zinc-600 dark:text-zinc-400">{title}</div>
          <SystemStatus health={health} />
          {demo && <UserSwitcher users={personas} current={me} onChange={switchTo} />}
        </header>
        {health?.public_demo && <p className="shrink-0 bg-brand-50 px-5 py-1.5 text-center text-xs text-brand-900 dark:bg-brand-950 dark:text-brand-200">Public demo with made-up documents. Changes are switched off, and only you see your questions here. Please don&apos;t enter anything confidential.</p>}
        <main className="min-h-0 flex-1 overflow-y-auto">
          {/* Chat stays mounted so an answer keeps streaming while the user looks at another page. */}
          <div className={cn("h-full", tab !== "chat" && "hidden")}>
            <ChatView user={me} docs={docs} matrix={demo ? matrix : null} demo={demo} workspace={workspace} conversationId={convId} incoming={incoming} onSaved={onSaved} onOpenDoc={setOpenDoc} onGo={go} />
          </div>
          <Suspense fallback={tab === "chat" ? null : <div className="mx-auto max-w-5xl"><Skeleton /></div>}>
            {tab === "shared" && <SharedView id={routeId!} docs={docs ?? []} onOpenDoc={setOpenDoc} />}
            {tab === "library" && <DocumentsView me={me} docs={docs} maxUploadMb={health?.max_upload_mb ?? 20} onChanged={loadDocs} />}
            {tab === "requests" && <RequestsView me={me} docs={docs ?? []} onResolved={() => { loadPending(); loadDocs(); }} />}
            {tab === "compare" && demo && <CompareView users={personas} health={health ?? null} />}
            {tab === "matrix" && <MatrixView matrix={matrix} current={me} onRefresh={loadDocs} onSelectUser={demo ? switchTo : undefined} />}
            {tab === "users" && admin && <UsersView me={me} onChanged={loadDocs} />}
            {tab === "exposure" && admin && <ExposureView version={docs} onOpenDoc={setOpenDoc} />}
            {tab === "analytics" && isAuditor(me) && <AnalyticsView />}
            {tab === "audit" && <AuditView user={me} users={demo ? personas : matrix?.users ?? [me]} onSwitch={switchTo} />}
            {tab === "workspace" && admin && <WorkspaceView workspace={workspace} hosted={!!health?.llm.hosted} onSaved={setWorkspace} />}
            {tab === "settings" && <SettingsView profile={me} onProfile={onProfile} onWiped={() => { setLastConv(null); loadConvs(); }} />}
            {openDoc && <DocDrawer id={openDoc} me={me} onClose={() => setOpenDoc(null)} onChanged={loadDocs} />}
          </Suspense>
        </main>
      </div>
      {palette && <CommandPalette commands={commands} onClose={() => setPalette(false)} onAsk={(q) => { go("chat"); setIncoming({ id: Date.now(), q }); }} />}
    </div>
  );
}

function AccountMenu({ me, dark, onTheme, onSettings, onSignOut }: { me: Profile; dark: boolean; onTheme: () => void; onSettings: () => void; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", away);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", away); };
  }, [open]);
  const item = (label: string, Icon: LucideIcon, run: () => void) => <button onClick={() => { setOpen(false); run(); }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800"><Icon className="size-4 text-zinc-500" />{label}</button>;
  return (
    <div ref={ref} className="relative shrink-0 border-t border-zinc-200 p-2 dark:border-zinc-800">
      {open && <div className="absolute inset-x-2 bottom-full mb-1 animate-fade-in rounded-xl border border-zinc-200 bg-white p-1 shadow-xl dark:border-zinc-700 dark:bg-zinc-900">{item("Settings", Settings, onSettings)}{item(dark ? "Light theme" : "Dark theme", dark ? Sun : Moon, onTheme)}{item("Sign out", LogOut, onSignOut)}</div>}
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label="Account menu" className="flex w-full items-center gap-2.5 rounded-lg p-2 text-left hover:bg-zinc-200/60 dark:hover:bg-zinc-800">
        <Avatar user={me} size="sm" /><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{me.display_name}</span><span className="block truncate text-xs text-zinc-500">{me.tenant_id}</span></span><ChevronsUpDown className="size-4 text-zinc-400" />
      </button>
    </div>
  );
}

function SystemStatus({ health }: { health: Health | null | undefined }) {
  const [open, setOpen] = useState(false);
  return <>
    <button onClick={() => setOpen(true)} aria-label="System status"><ProviderPill health={health} /></button>
    {open && <Dialog title="System status" onClose={() => setOpen(false)}><ProviderCard health={health ?? null} /></Dialog>}
  </>;
}

/** Today / Yesterday / Last 7 days / Older, by the local calendar. */
function period(iso: string) {
  const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
  const days = Math.ceil((midnight.getTime() - new Date(iso).getTime()) / 86_400_000);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days <= 7 ? "Last 7 days" : "Older";
}

function ConversationList({ convs, active, onOpen, onChanged }: { convs: Conversation[] | null; active: string | null; onOpen: (id: string) => void; onChanged: (deleted?: string) => void }) {
  const toast = useToast();
  const [renaming, setRenaming] = useState<Conversation | null>(null);
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const run = async (fn: () => Promise<unknown>, deleted?: string) => {
    try { await fn(); onChanged(deleted); } catch (e) { toast("error", "That didn't work", (e as Error).message); }
    setRenaming(null); setDeleting(null);
  };
  return (
    <div className="min-h-24 flex-1 overflow-y-auto border-t border-zinc-200 px-3 py-2 dark:border-zinc-800">
      <ul className="space-y-0.5">
        {convs?.map((c, i) => (
          <li key={c.id}>
            {period(c.updated_at) !== (i ? period(convs[i - 1].updated_at) : "") && <div className="px-3 pt-2 pb-1 text-xs font-medium text-zinc-500">{period(c.updated_at)}</div>}
            <div className={cn("group flex h-8 items-center rounded-lg text-sm", active === c.id ? "bg-zinc-200/80 dark:bg-zinc-800" : "text-zinc-600 hover:bg-zinc-200/60 dark:text-zinc-400 dark:hover:bg-zinc-800")}>
              <button onClick={() => onOpen(c.id)} title={c.title} className="min-w-0 flex-1 truncate px-3 py-1.5 text-left">{c.title}</button>
              <span className="hidden shrink-0 pr-1.5 group-focus-within:flex group-hover:flex">
                <button onClick={() => setRenaming(c)} aria-label={`Rename ${c.title}`} className="p-1 text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200"><Pencil className="size-3.5" /></button>
                <button onClick={() => setDeleting(c)} aria-label={`Delete ${c.title}`} className="p-1 text-zinc-400 hover:text-rose-600"><Trash2 className="size-3.5" /></button>
              </span>
            </div>
          </li>
        ))}
        {convs?.length === 0 && <li className="px-3 py-2 text-xs text-zinc-500">Your conversations will appear here</li>}
      </ul>
      {renaming && (
        <Dialog title="Rename conversation" onClose={() => setRenaming(null)}>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); const title = String(new FormData(e.currentTarget).get("title")).trim(); if (title) run(() => api(`/conversations/${renaming.id}`, { method: "PATCH", body: { title } })); }}>
            <input name="title" aria-label="Title" className={inputCls} defaultValue={renaming.title} maxLength={120} required /><Button variant="primary">Save</Button>
          </form>
        </Dialog>
      )}
      {deleting && <Confirm title="Delete this conversation?" action="Delete" onClose={() => setDeleting(null)} onConfirm={() => run(() => api(`/conversations/${deleting.id}`, { method: "DELETE" }), deleting.id)}>“{deleting.title}” will be removed for good. The audit log keeps a record of the questions.</Confirm>}
    </div>
  );
}
