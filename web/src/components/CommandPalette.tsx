import { CornerDownLeft, Search, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn } from "./ui";

export interface Command { id: string; group: string; label: string; hint?: string; icon: LucideIcon; run: () => void }

/** Every word of the query has to appear somewhere in the command. */
const matches = (c: Command, q: string) => q.toLowerCase().split(/\s+/).every((w) => `${c.label} ${c.group} ${c.hint ?? ""}`.toLowerCase().includes(w));

export function CommandPalette({ commands, onAsk, onClose }: { commands: Command[]; onAsk: (q: string) => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  useEffect(() => { ref.current?.showModal(); }, []);
  const found = q.trim() ? commands.filter((c) => matches(c, q.trim())).slice(0, 12) : commands.slice(0, 14);
  const list: Command[] = q.trim() ? [...found, { id: "ask", group: "Ask", label: `Ask “${q.trim()}”`, icon: Search, run: () => onAsk(q.trim()) }] : found;
  const pick = (c: Command | undefined) => { if (c) { ref.current?.close(); c.run(); } };
  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAt((i) => (i + (e.key === "ArrowDown" ? 1 : list.length - 1)) % list.length); }
    if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); pick(list[at]); }
  };
  useEffect(() => { document.getElementById(`cmd-${at}`)?.scrollIntoView({ block: "nearest" }); }, [at]);
  return (
    <dialog ref={ref} onClose={onClose} onMouseDown={(e) => { if (e.target === ref.current) ref.current?.close(); }} aria-label="Search and commands"
      className="mx-auto mt-[12vh] w-[calc(100vw-2rem)] max-w-xl animate-fade-in overflow-hidden rounded-2xl border border-zinc-200 bg-white p-0 text-zinc-900 shadow-2xl backdrop:bg-zinc-950/40 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-100">
      <div className="flex items-center gap-3 border-b border-zinc-100 px-4 dark:border-zinc-800">
        <Search className="size-4 text-zinc-400" />
        <input autoFocus role="combobox" aria-expanded aria-controls="cmd-list" aria-activedescendant={`cmd-${at}`} aria-label="Search" value={q} onChange={(e) => { setQ(e.target.value); setAt(0); }} onKeyDown={key}
          placeholder="Go to a page, document or conversation, or ask" className="h-12 flex-1 bg-transparent text-sm outline-none placeholder:text-zinc-400" />
      </div>
      <ul id="cmd-list" role="listbox" className="max-h-[50vh] overflow-y-auto p-2">
        {list.map((c, i) => (
          <li key={c.id} role="presentation">
            {c.group !== list[i - 1]?.group && <div className="px-2.5 pt-2 pb-1 text-[11px] font-medium text-zinc-500">{c.group}</div>}
            <button id={`cmd-${i}`} role="option" aria-selected={i === at} tabIndex={-1} onMouseMove={() => setAt(i)} onClick={() => pick(c)}
              className={cn("flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left text-sm", i === at && "bg-zinc-100 dark:bg-zinc-800")}>
              <c.icon className="size-4 shrink-0 text-zinc-400" /><span className="truncate">{c.label}</span>
              {c.hint && <span className="ml-auto shrink-0 text-xs text-zinc-500">{c.hint}</span>}
              {i === at && <CornerDownLeft className={cn("size-3.5 shrink-0 text-zinc-400", !c.hint && "ml-auto")} />}
            </button>
          </li>
        ))}
      </ul>
    </dialog>
  );
}
