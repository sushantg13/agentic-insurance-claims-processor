import { useEffect, useState, type ReactNode } from "react";
import { Jump } from "./Jump";

const PAGES = [
  { href: "#/", label: "Start", match: (hash: string) => hash === "" || hash === "#/" },
  { href: "#/map", label: "Map", match: (hash: string) => hash.startsWith("#/map") },
  { href: "#/claims", label: "Claims", match: (hash: string) => hash.startsWith("#/claims") },
  { href: "#/docs", label: "Docs", match: (hash: string) => hash.startsWith("#/docs") },
];

// The developer view's frame: four pages down the side, and ⌘K to jump anywhere.
export function Rail({ hash, children }: { hash: string; children: ReactNode }) {
  const [jumping, setJumping] = useState(false);
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setJumping((open) => !open);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  return (
    <div className="dev">
      <nav className="rail" aria-label="Developer pages">
        {PAGES.map((page) => (
          <a key={page.href} href={page.href} className={page.match(hash) ? "on" : ""}>
            {page.label}
          </a>
        ))}
        <button className="jump-button" onClick={() => setJumping(true)} title="Jump to a claim, step, resource or doc">
          <span>Jump</span> <kbd>⌘K</kbd>
        </button>
      </nav>
      <div className="dev-main">{children}</div>
      {jumping && <Jump onClose={() => setJumping(false)} />}
    </div>
  );
}
