import { Inbox } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate, isAdmin, type AccessRequest, type LibraryDoc, type Profile } from "../api";
import { useToast } from "../components/toast";
import { Avatar, Badge, Button, Card, Dialog, EmptyState, Field, inputCls, PageHeader, Spinner } from "../components/ui";

const TONE = { pending: "warn", approved: "success", denied: "danger" } as const;

/** Also opened from Chat, prefilled with the question that found nothing. */
export function RequestDialog({ topic: initial = "", onClose, onSent }: { topic?: string; onClose: () => void; onSent?: () => void }) {
  const toast = useToast();
  const [topic, setTopic] = useState(initial);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/access-requests", { method: "POST", body: { topic: topic.trim(), reason: reason.trim() } });
      toast("success", "Request sent", "An admin of your organization will look at it.");
      onSent?.(); onClose();
    } catch (x) { toast("error", "Couldn't send the request", (x as Error).message); setBusy(false); }
  };
  return (
    <Dialog title="Request access" onClose={onClose}>
      <form onSubmit={send} className="space-y-4">
        <Field label="What do you need to know?"><textarea className={inputCls} rows={3} required minLength={3} maxLength={500} value={topic} onChange={(e) => setTopic(e.target.value)} /></Field>
        <Field label="Why?" hint="optional"><textarea className={inputCls} rows={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <div className="flex justify-end gap-2"><Button type="button" onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy}>Send request</Button></div>
      </form>
    </Dialog>
  );
}

export function RequestsView({ me, docs, onResolved }: { me: Profile; docs: LibraryDoc[]; onResolved: () => void }) {
  const toast = useToast();
  const admin = isAdmin(me);
  const [mine, setMine] = useState<AccessRequest[] | null>(null);
  const [all, setAll] = useState<AccessRequest[]>([]);
  const [creating, setCreating] = useState(false);
  const [deciding, setDeciding] = useState<AccessRequest | null>(null);
  const load = useCallback(() => {
    const fail = (e: Error) => toast("error", "Couldn't load requests", e.message);
    api<AccessRequest[]>("/access-requests/mine").then(setMine).catch(fail);
    if (admin) api<AccessRequest[]>("/access-requests").then(setAll).catch(fail);
  }, [admin, toast]);
  useEffect(load, [load]);

  return (
    <div className="mx-auto max-w-4xl p-6">
      <PageHeader title="Access requests" description="Ask for information you can't find. Admins decide who gets access to what."
        actions={<Button variant="primary" onClick={() => setCreating(true)}>New request</Button>} />
      {admin && <Section title="From your organization" empty="Nobody has asked for access." list={all.filter((r) => r.user_id !== me.user_id)} me={me} onDecide={setDeciding} />}
      {mine === null ? <Spinner /> : <Section title="Your requests" empty="You haven't requested anything." list={mine} me={me} />}
      {creating && <RequestDialog onClose={() => setCreating(false)} onSent={load} />}
      {deciding && <DecideDialog request={deciding} docs={docs.filter((d) => d.can_manage)} onClose={() => setDeciding(null)} onDone={() => { setDeciding(null); load(); onResolved(); }} />}
    </div>
  );
}

function Section({ title, empty, list, me, onDecide }: { title: string; empty: string; list: AccessRequest[]; me: Profile; onDecide?: (r: AccessRequest) => void }) {
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-sm font-semibold">{title}</h2>
      <Card>
        {!list.length ? <EmptyState icon={<Inbox className="size-5" />} title={empty} /> : (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {list.map((r) => (
              <li key={r.id} className="flex items-start gap-3 p-4">
                <Avatar user={{ user_id: r.user_id, tenant_id: me.tenant_id }} />
                <div className="min-w-0 flex-1 text-sm">
                  <div className="flex flex-wrap items-center gap-2"><b>{r.user_id}</b><span className="text-xs text-zinc-400">{fmtDate(r.created_at)}</span><Badge tone={TONE[r.status]}>{r.status}</Badge></div>
                  <p className="mt-1 break-words">{r.topic}</p>
                  {r.reason && <p className="mt-0.5 break-words text-zinc-500">{r.reason}</p>}
                  {r.resolved_at && (r.note || r.doc_id) && <p className="mt-2 rounded-lg bg-zinc-50 px-3 py-2 text-xs text-zinc-600 dark:bg-zinc-800/60 dark:text-zinc-300">{r.doc_id && <>Granted <span className="font-mono">{r.doc_id}</span>. </>}{r.note}</p>}
                </div>
                {onDecide && r.status === "pending" && <Button size="sm" onClick={() => onDecide(r)}>Decide</Button>}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </section>
  );
}

function DecideDialog({ request: r, docs, onClose, onDone }: { request: AccessRequest; docs: LibraryDoc[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [docId, setDocId] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const decide = async (approve: boolean) => {
    setBusy(true); setErr(null);
    try {
      await api(`/access-requests/${r.id}/resolve`, { method: "POST", body: { approve, doc_id: approve && docId ? docId : null, note: note.trim() } });
      toast("success", approve ? "Request approved" : "Request denied"); onDone();
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  };
  return (
    <Dialog title={`Request from ${r.user_id}`} onClose={onClose}>
      <p className="text-sm">{r.topic}</p>
      {r.reason && <p className="mt-1 text-sm text-zinc-500">{r.reason}</p>}
      <div className="mt-5 space-y-4">
        <Field label="Give read access to" hint="when approving">
          <select className={inputCls} value={docId} onChange={(e) => setDocId(e.target.value)}>
            <option value="">No document (just reply)</option>
            {docs.map((d) => <option key={d.doc_id} value={d.doc_id}>{d.title} ({d.classification})</option>)}
          </select>
        </Field>
        <Field label="Reply" hint={`${r.user_id} will see this`}><textarea className={inputCls} rows={3} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        {err && <p role="alert" className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}
        <div className="flex justify-end gap-2"><Button disabled={busy} onClick={() => decide(false)}>Deny</Button><Button variant="primary" loading={busy} onClick={() => decide(true)}>Approve</Button></div>
      </div>
    </Dialog>
  );
}
