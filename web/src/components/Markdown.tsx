import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export type Cites = Map<string, { n: number; title: string }>;

/**
 * Renders model output and documents safely: react-markdown never renders raw HTML.
 * With `cites`, references like [acme-handbook] to a known source become numbered buttons.
 */
export const Markdown = memo(function Markdown({ text, cites, onCite }: { text: string; cites?: Cites; onCite?: (docId: string) => void }) {
  const linked = !cites ? text : text
    .replace(/【([^】†]+?)(?:†[^】]*)?】/g, "[$1]") // gpt-oss style citations
    .replace(/\[(?:doc_id=)?"?([a-z0-9][a-z0-9_-]*)"?\](?!\()/g, (whole, id: string) => (cites.has(id) ? `[${cites.get(id)!.n}](#cite:${id})` : whole));
  return (
    <div className="prose-answer text-[15px] leading-7">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          img: () => null, // a remote image in a document or answer could leak that it was read
          a: ({ href, children }) => {
            const id = href?.startsWith("#cite:") ? href.slice(6) : null;
            if (!id) return <a href={href} target="_blank" rel="noreferrer noopener" className="text-brand-600 underline underline-offset-2 dark:text-brand-400">{children}</a>;
            const title = cites?.get(id)?.title;
            return (
              <button type="button" onClick={() => onCite?.(id)} title={title} aria-label={`Source ${children}: ${title}`}
                className="mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-0.5 items-center justify-center rounded-md bg-brand-100 px-1 text-[11px] font-semibold text-brand-800 hover:bg-brand-600 hover:text-white dark:bg-brand-500/20 dark:text-brand-200 dark:hover:bg-brand-500">
                {children}
              </button>
            );
          },
        }}
      >
        {linked}
      </ReactMarkdown>
    </div>
  );
});
