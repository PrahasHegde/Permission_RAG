import { Users } from "lucide-react";
import { useEffect, useState } from "react";
import { api, fmtDate, type LibraryDoc, type SharedConversation, type Source } from "../api";
import { Exchange, SourcePanel } from "../components/Answer";
import { EmptyState, Skeleton } from "../components/ui";

export function SharedView({ id, docs, onOpenDoc }: { id: string; docs: LibraryDoc[]; onOpenDoc: (id: string) => void }) {
  const [conv, setConv] = useState<SharedConversation | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [source, setSource] = useState<Source | null>(null);
  useEffect(() => { setConv(null); setErr(null); setSource(null); api<SharedConversation>(`/shared/${id}`).then(setConv).catch((e) => setErr(e.message)); }, [id]);
  if (err) return <EmptyState icon={<Users className="size-5" />} title="Can't open this conversation">{err}</EmptyState>;
  if (!conv) return <div className="mx-auto max-w-3xl"><Skeleton /></div>;
  return (
    <div className="flex h-full">
      <div className="min-w-0 flex-1 overflow-y-auto"><div className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
        <h1 className="text-xl font-semibold tracking-tight">{conv.title}</h1>
        <p className="mt-1 mb-8 text-sm text-zinc-500">Shared by {conv.user_id}, {fmtDate(conv.updated_at)}. You only see what your own access allows.</p>
        <div className="space-y-10">{conv.messages.map((m) => <Exchange key={m.id} msg={m} docs={docs} openSource={source} onSource={setSource} />)}</div>
      </div></div>
      {source && <SourcePanel source={source} onClose={() => setSource(null)} onOpenDoc={onOpenDoc} />}
    </div>
  );
}
