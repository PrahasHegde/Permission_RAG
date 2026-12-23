import { Plus, X } from "lucide-react";
import { useState } from "react";
import { api, type Workspace } from "../api";
import { useToast } from "../components/toast";
import { Button, Card, cn, Field, IconButton, inputCls, PageHeader } from "../components/ui";

const ACCENTS: Workspace["accent"][] = ["indigo", "blue", "teal", "emerald", "rose", "orange"];

export function WorkspaceView({ workspace, hosted, onSaved }: { workspace: Workspace; hosted: boolean; onSaved: (w: Workspace) => void }) {
  const toast = useToast();
  const [w, setW] = useState(workspace);
  const [busy, setBusy] = useState(false);
  const set = <K extends keyof Workspace>(k: K, v: Workspace[K]) => setW((o) => ({ ...o, [k]: v }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true);
    try {
      const saved = await api<Workspace>("/workspace", { method: "PUT", body: { ...w, name: w.name.trim(), suggestions: w.suggestions.map((s) => s.trim()).filter(Boolean) } });
      setW(saved); onSaved(saved); toast("success", "Workspace saved");
    } catch (x) { toast("error", "Couldn't save", (x as Error).message); } finally { setBusy(false); }
  };
  const section = "grid gap-x-8 gap-y-4 p-6 md:grid-cols-[220px_1fr]";
  const intro = (title: string, text: string) => <div><h2 className="text-sm font-semibold">{title}</h2><p className="mt-1 text-xs text-zinc-500">{text}</p></div>;
  return (
    <form onSubmit={save} className="mx-auto max-w-4xl p-6">
      <PageHeader title="Workspace" description="Applies to everyone in your organization." actions={<Button variant="primary" loading={busy}>Save changes</Button>} />
      <Card className="divide-y divide-zinc-100 dark:divide-zinc-800">
        <section className={section}>{intro("Branding", "What people see when they open the app.")}
          <div className="space-y-4">
            <Field label="Name"><input className={inputCls} maxLength={60} value={w.name} onChange={(e) => set("name", e.target.value)} placeholder="Acme Answers" /></Field>
            <fieldset><legend className="mb-1.5 text-sm font-medium">Color</legend><div className="flex gap-2.5">{ACCENTS.map((a) => (
              <label key={a} title={a} className={cn("size-8 cursor-pointer rounded-full ring-2 ring-offset-2 ring-offset-white has-focus-visible:outline-2 has-focus-visible:outline-offset-4 dark:ring-offset-zinc-900", w.accent === a ? "ring-zinc-900 dark:ring-white" : "ring-transparent")} style={{ background: `var(--color-${a}-600)` }}>
                <input type="radio" name="accent" className="sr-only" aria-label={a} checked={w.accent === a} onChange={() => set("accent", a)} /></label>
            ))}</div></fieldset>
          </div>
        </section>
        <section className={section}>{intro("Start page", "Help people ask good questions.")}
          <div className="space-y-4">
            <Field label="Welcome text"><input className={inputCls} maxLength={300} value={w.welcome} onChange={(e) => set("welcome", e.target.value)} placeholder="Ask a question and get an answer with its sources." /></Field>
            <div><div className="mb-1.5 text-sm font-medium">Suggested questions</div>
              <div className="space-y-2">{w.suggestions.map((s, i) => <div key={i} className="flex gap-1"><input aria-label={`Suggested question ${i + 1}`} className={inputCls} maxLength={200} value={s} onChange={(e) => set("suggestions", w.suggestions.map((x, j) => (j === i ? e.target.value : x)))} /><IconButton label="Remove" onClick={() => set("suggestions", w.suggestions.filter((_, j) => j !== i))}><X className="size-4" /></IconButton></div>)}</div>
              {w.suggestions.length < 6 && <Button type="button" size="sm" variant="ghost" className="mt-2" onClick={() => set("suggestions", [...w.suggestions, ""])}><Plus className="size-3.5" />Add a question</Button>}
            </div>
            <Field label="Notice below the question box"><input className={inputCls} maxLength={300} value={w.notice} onChange={(e) => set("notice", e.target.value)} placeholder="Internal use only. Check important answers." /></Field>
          </div>
        </section>
        <section className={section}>{intro("Data protection", "Every change here is recorded in the audit log.")}
          <div className="space-y-4">
            <Field label="Hide sensitive data from the model">
              <select className={inputCls} value={w.masking} onChange={(e) => set("masking", e.target.value as Workspace["masking"])}>
                <option value="off">Never</option><option value="hosted">When the model runs outside our servers</option><option value="always">Always</option>
              </select>
            </Field>
            <p className="text-xs text-zinc-500">Masks card and bank numbers, passwords, keys, emails and phone numbers in the prompt. Readers still see them in the sources. The current model runs <b>{hosted ? "outside your servers" : "on your own servers"}</b>.</p>
            <Field label="Delete conversations that haven't been used for">
              <select className={inputCls} value={w.retention_days} onChange={(e) => set("retention_days", +e.target.value)}>
                {[...new Set([0, 30, 90, 180, 365, w.retention_days])].sort((a, b) => a - b).map((d) => <option key={d} value={d}>{d ? `${d} days` : "Never delete"}</option>)}
              </select>
            </Field>
            {w.retention_days > 0 && w.retention_days !== workspace.retention_days && <p className="text-xs font-medium text-amber-800 dark:text-amber-400">Older conversations will be deleted for good within an hour of saving.</p>}
          </div>
        </section>
      </Card>
    </form>
  );
}
