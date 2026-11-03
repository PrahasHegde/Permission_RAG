import ReactMarkdown from "react-markdown";

/**
 * Renders model output safely: react-markdown never renders raw HTML.
 * Citations like [acme-handbook] (or [doc_id="acme-handbook"]) become chips.
 */
export function Markdown({ text, onCite }: { text: string; onCite?: (docId: string) => void }) {
  const linked = text
    .replace(/【([^】†]+?)(?:†[^】]*)?】/g, "[$1]") // gpt-oss style citations
    .replace(/\[(?:doc_id=)?"?([a-z0-9][a-z0-9_-]*)"?\](?!\()/g, "[$1](#cite:$1)");
  return (
    <div className="prose-answer text-sm leading-relaxed">
      <ReactMarkdown
        components={{
          a: ({ href, children }) => {
            if (href?.startsWith("#cite:")) {
              const id = href.slice(6);
              return (
                <button type="button" onClick={() => onCite?.(id)}
                  className="mx-0.5 inline-flex items-center rounded-md bg-indigo-50 px-1.5 py-px align-baseline font-mono text-[11px] font-medium text-indigo-700 ring-1 ring-indigo-600/15 ring-inset hover:bg-indigo-100 dark:bg-indigo-500/10 dark:text-indigo-300 dark:ring-indigo-400/20">
                  {children}
                </button>
              );
            }
            return <a href={href} target="_blank" rel="noreferrer noopener" className="text-indigo-600 underline dark:text-indigo-400">{children}</a>;
          },
        }}
      >
        {linked}
      </ReactMarkdown>
    </div>
  );
}
