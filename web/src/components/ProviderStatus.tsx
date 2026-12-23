import { Cloud, Cpu, ExternalLink } from "lucide-react";
import type { Health } from "../api";
import { cn } from "./ui";

const PROVIDER_NAMES: Record<string, string> = {
  ollama: "Ollama (local)", groq: "Groq", openrouter: "OpenRouter", builtin: "Built in", openai_compatible: "OpenAI-compatible",
};

export const providerName = (p?: string | null) => (p ? PROVIDER_NAMES[p] ?? p : "—");

function Dot({ ok }: { ok: boolean | undefined }) {
  return (
    <span className="relative flex size-2">
      {ok && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-50" />}
      <span className={cn("relative inline-flex size-2 rounded-full", ok === undefined ? "bg-zinc-300" : ok ? "bg-emerald-500" : "bg-rose-500")} />
    </span>
  );
}

export function ProviderPill({ health }: { health: Health | null | undefined }) {
  const ok = health ? health.llm.ok && health.embeddings.ok : undefined;
  return (
    <div className="hidden items-center gap-2 rounded-full border border-zinc-200 px-3 py-1 text-xs text-zinc-600 md:flex dark:border-zinc-800 dark:text-zinc-400"
      title={health ? [health.llm.detail, health.embeddings.detail].filter(Boolean).join("\n") || "All systems operational" : "Server unreachable"}>
      <Dot ok={ok} />
      {health ? <><span className="font-medium text-zinc-800 dark:text-zinc-200">{health.llm.model}</span><span className="text-zinc-400">·</span>{providerName(health.llm.provider)}</>
        : health === undefined ? "checking…" : "server unreachable"}
    </div>
  );
}

export function ProviderCard({ health }: { health: Health | null }) {
  if (!health) {
    return <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">API server unreachable.</div>;
  }
  const { llm, embeddings } = health;
  return (
    <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/80 p-3 text-xs dark:border-zinc-800 dark:bg-zinc-900">
      <div>
        <div className="mb-1 flex items-center justify-between text-[11px] font-semibold tracking-wider text-zinc-400 uppercase">
          Generation <Dot ok={llm.ok} />
        </div>
        <div className="flex items-center gap-1.5 font-medium text-zinc-800 dark:text-zinc-200">
          {llm.hosted ? <Cloud className="size-3.5 text-sky-500" /> : <Cpu className="size-3.5 text-emerald-500" />}
          <span className="truncate" title={llm.model}>{llm.model}</span>
        </div>
        <div className="text-zinc-500">{providerName(llm.provider)} · open-weight</div>
        {llm.detail && <div className="mt-1 text-rose-600 dark:text-rose-400">{llm.detail}</div>}
      </div>
      <div>
        <div className="mb-1 flex items-center justify-between text-[11px] font-semibold tracking-wider text-zinc-400 uppercase">
          Embeddings <Dot ok={embeddings.ok} />
        </div>
        <div className="flex items-center gap-1.5 font-medium text-zinc-800 dark:text-zinc-200">{embeddings.provider === "openai_compatible" ? <Cloud className="size-3.5 text-sky-500" /> : <Cpu className="size-3.5 text-emerald-500" />}{embeddings.model}</div>
        <div className="text-zinc-500">{embeddings.provider === "openai_compatible" ? "hosted · document text is sent to this service" : embeddings.provider === "builtin" ? "runs inside the app, no outside service" : "local · documents never leave this machine"}</div>
        {embeddings.detail && <div className="mt-1 text-rose-600 dark:text-rose-400">{embeddings.detail}</div>}
      </div>
      {llm.hosted ? (
        <p className="border-t border-zinc-200 pt-2 text-zinc-500 dark:border-zinc-800">
          Only <b>authorized</b> chunks for the asking user are sent to {providerName(llm.provider)}.
        </p>
      ) : (
        <a href="https://console.groq.com/keys" target="_blank" rel="noreferrer"
          className="flex items-start gap-1.5 border-t border-zinc-200 pt-2 text-brand-600 hover:underline dark:border-zinc-800 dark:text-brand-400">
          <ExternalLink className="mt-0.5 size-3 shrink-0" />
          <span>Faster answers: add a free Groq key as <code>GROQ_API_KEY</code> in <code>.env</code></span>
        </a>
      )}
    </div>
  );
}
