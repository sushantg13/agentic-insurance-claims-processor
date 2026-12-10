import { Marked, lexer, type Tokens } from "marked";
import { useEffect, useMemo } from "react";
import { codeLink, useSystem } from "./format";

// The README and docs/*.md, bundled when the page is built, so the docs are those of what is deployed.
// They come from the repository, never from users, so their HTML is shown as written.
const FILES = {
  ...import.meta.glob("../../../../../../README.md", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../../../../../../docs/*.md", { query: "?raw", import: "default", eager: true }),
} as Record<string, string>;

export interface Doc {
  id: string;
  file: string;
  title: string;
  markdown: string;
  headings: { depth: number; text: string; slug: string }[];
}

export const slug = (text: string) =>
  text
    .toLowerCase()
    .replace(/<[^>]+>|[`*_[\]()]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

export const DOCS: Doc[] = Object.entries(FILES)
  .map(([path, markdown]) => {
    const file = path.replace(/^(\.\.\/)+/, "");
    const headings = lexer(markdown)
      .filter((token): token is Tokens.Heading => token.type === "heading")
      .map((token) => ({ depth: token.depth, text: token.text.replace(/`/g, ""), slug: slug(token.text) }));
    const title = headings.find((heading) => heading.depth === 1)?.text ?? file;
    return { id: file === "README.md" ? "README" : file.replace(/^docs\/|\.md$/g, ""), file, title, markdown, headings };
  })
  .sort((a, b) => (a.id === "README" ? -1 : b.id === "README" ? 1 : a.title.localeCompare(b.title)));

export function Docs({ docId, anchor }: { docId?: string; anchor?: string }) {
  const doc = DOCS.find((d) => d.id === docId) ?? DOCS[0];
  const { data: system } = useSystem();
  const html = useMemo(() => render(doc, system?.repo_url ?? ""), [doc, system?.repo_url]);

  useEffect(() => {
    if (anchor) document.getElementById(anchor)?.scrollIntoView({ block: "start" });
    else window.scrollTo(0, 0);
  }, [doc.id, anchor, html]);

  const contents = doc.headings.filter((heading) => heading.depth === 2 || heading.depth === 3);
  return (
    <div className="page docs">
      <aside className="docs-side">
        <div className="docs-files">
          {DOCS.map((d) => (
            <a key={d.id} href={`#/docs/${d.id}`} className={d.id === doc.id ? "on" : ""}>
              {d.title}
            </a>
          ))}
        </div>
        <div className="docs-contents">
          <div className="faint">On this page</div>
          {contents.map((heading) => (
            <a
              key={heading.slug}
              href={`#/docs/${doc.id}/${heading.slug}`}
              className={`depth-${heading.depth} ${heading.slug === anchor ? "on" : ""}`}
            >
              {heading.text}
            </a>
          ))}
        </div>
      </aside>
      <article className="card pad markdown" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}

function render(doc: Doc, repo: string): string {
  const marked = new Marked({
    renderer: {
      heading({ tokens, depth, text }) {
        return `<h${depth} id="${slug(text)}">${this.parser.parseInline(tokens)}</h${depth}>`;
      },
      link({ href, tokens }) {
        const label = this.parser.parseInline(tokens);
        if (/^[a-z]+:/i.test(href)) return `<a href="${href}" target="_blank" rel="noopener">${label}</a>`;
        if (href.startsWith("#")) return `<a href="#/docs/${doc.id}/${href.slice(1)}">${label}</a>`;
        const path = href.replace(/^\.\//, "").replace(/^\.\.\//, "");
        const other = DOCS.find((d) => d.file === path || d.file === `docs/${path}`);
        if (other) return `<a href="#/docs/${other.id}">${label}</a>`;
        return repo ? `<a href="${codeLink(repo, path, /\.[a-z]+$/i.test(path))}" target="_blank" rel="noopener">${label}</a>` : label;
      },
    },
  });
  return marked.parse(doc.markdown, { async: false }) as string;
}
