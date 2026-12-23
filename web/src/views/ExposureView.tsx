import { ShieldCheck, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, plural, type Exposure } from "../api";
import { useToast } from "../components/toast";
import { Badge, Card, ClassBadge, EmptyState, PageHeader, Skeleton } from "../components/ui";

export function ExposureView({ version, onOpenDoc }: { version: unknown; onOpenDoc: (id: string) => void }) {
  const toast = useToast();
  const [list, setList] = useState<Exposure[] | null>(null);
  const load = useCallback(() => { api<Exposure[]>("/exposure").then(setList).catch((e) => toast("error", "Couldn't load the report", e.message)); }, [toast]);
  useEffect(load, [load, version]); // `version` changes when a document does
  const high = list?.filter((d) => d.severity === "high").length ?? 0;
  return (
    <div className="mx-auto max-w-5xl p-6">
      <PageHeader title="Exposure" description="Documents with sensitive data, or open to more people than their classification suggests. An assistant makes such documents easy to find, so fix them first." />
      <Card>
        {!list ? <Skeleton /> : !list.length ? <EmptyState icon={<ShieldCheck className="size-5 text-emerald-600" />} title="Nothing found">None of the documents you manage contain recognizable sensitive data or are open too widely.</EmptyState> : <>
          <p className="border-b border-zinc-100 px-5 py-3 text-sm text-zinc-600 dark:border-zinc-800 dark:text-zinc-400"><b className="text-zinc-900 dark:text-zinc-100">{plural(list.length, "document")}</b> to look at{high > 0 && <>, <b className="text-rose-700 dark:text-rose-400">{high} urgent</b></>}</p>
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {list.map((d) => (
              <li key={d.doc_id}><button onClick={() => onOpenDoc(d.doc_id)} className="flex w-full flex-wrap items-start gap-x-4 gap-y-2 px-5 py-4 text-left hover:bg-zinc-50 dark:hover:bg-zinc-800/50">
                <div className="min-w-0 flex-1 basis-72">
                  <div className="flex flex-wrap items-center gap-2 text-sm font-medium">{d.title}<ClassBadge value={d.classification} />{d.severity === "high" && <Badge tone="danger"><TriangleAlert className="size-3" />urgent</Badge>}</div>
                  {d.reasons.map((r) => <p key={r} className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">{r}</p>)}
                  <div className="mt-2 flex flex-wrap gap-1">{Object.entries(d.findings).map(([k, n]) => <Badge key={k}>{n} × {k}</Badge>)}</div>
                </div>
                <div className="text-right text-xs text-zinc-500"><div className="text-sm text-zinc-900 tabular-nums dark:text-zinc-100">{d.readers} of {plural(d.people, "person").replace("persons", "people")}</div>can read it<div className="mt-1">Owner: {d.owner ?? "none"}</div></div>
              </button></li>
            ))}
          </ul>
        </>}
      </Card>
      <p className="mt-4 text-xs text-zinc-500">Finds passwords, keys, card and bank numbers, US social security numbers, email addresses and phone numbers by their format. It can&apos;t recognize names, addresses or health information. Documents above your clearance aren&apos;t included.</p>
    </div>
  );
}
