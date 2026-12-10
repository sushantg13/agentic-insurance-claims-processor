import { useEffect, useState, type ReactNode } from "react";
import { api, sendFile, type IntakeResult } from "../api";
import { Chip, money } from "./common";

function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const escape = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="card dialog" role="dialog" aria-modal="true" aria-label={title}>
        <div className="row">
          <h2>{title}</h2>
          <span className="spacer" />
          <button className="link" onClick={onClose} aria-label="Close">
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

// --- PDS ---

const guessProduct = (id: string) => (/MOTOR/.test(id) ? "motor" : /HOME/.test(id) ? "home" : "");

export function UploadPds({ onClose }: { onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [pdsId, setPdsId] = useState("");
  const [product, setProduct] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const choose = (chosen: File | null) => {
    setFile(chosen);
    setDone("");
    if (chosen) {
      const id = chosen.name.replace(/\.md$/i, "").toUpperCase();
      setPdsId(id);
      setProduct((current) => current || guessProduct(id));
    }
  };

  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const link = await api.uploadPds({ product, pds_id: pdsId.trim(), size: file.size });
      await sendFile(link, file);
      setDone(`${pdsId} is uploaded and ingestion has started. Follow it in the PDS library: it becomes Ready in a few minutes.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog title="Upload a PDS" onClose={onClose}>
      <p className="muted">
        The PDS as one Markdown file. Ingestion builds its knowledge bundle, exclusion catalogue and conditions; claims on
        it wait until it is Ready. A PDS can't be changed once ingested: a new version needs a new id.
      </p>
      <div className="form">
        <label htmlFor="pds-file">File</label>
        <input id="pds-file" type="file" accept=".md,text/markdown" onChange={(e) => choose(e.target.files?.[0] ?? null)} />
        <label>Product</label>
        <div className="row" role="radiogroup">
          {["home", "motor"].map((value) => (
            <button key={value} type="button" className={product === value ? "on" : ""} onClick={() => setProduct(value)}>
              {value === "home" ? "Home" : "Motor"}
            </button>
          ))}
        </div>
        {product === "motor" && <p className="note warn">Motor PDSs can't be built yet: ingestion will mark it Failed.</p>}
        <label htmlFor="pds-id">PDS id</label>
        <input id="pds-id" value={pdsId} onChange={(e) => setPdsId(e.target.value.toUpperCase())} placeholder="CLA-HOME-2027" />
        <p className="faint note">The id the policy register uses for this PDS.</p>
      </div>
      {error && <div className="error">{error}</div>}
      {done && <div className="success">{done}</div>}
      <div className="row actions">
        <span className="spacer" />
        <button onClick={onClose}>{done ? "Done" : "Cancel"}</button>
        {!done && (
          <button className="primary" onClick={upload} disabled={busy || !file || !product || !pdsId}>
            {busy ? "Uploading…" : "Upload"}
          </button>
        )}
      </div>
    </Dialog>
  );
}

// --- claim ---

interface Picked {
  claim: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  claimFile: File;
  files: { name: string; file: File }[]; // name: the path the claim JSON lists
  missing: string[];
  ignored: string[];
}

// A chosen file's path inside the claim folder: folder picks give "folder/docs/x", file picks just "x".
const relative = (file: File) => (file.webkitRelativePath ? file.webkitRelativePath.split("/").slice(1).join("/") : file.name);

async function pick(chosen: File[]): Promise<Picked> {
  const claims = chosen.filter((f) => /^claim-.+\.json$/.test(f.name) && !relative(f).includes("/"));
  if (claims.length !== 1) {
    throw new Error(claims.length ? "Choose one claim at a time: there is more than one claim-*.json." : "Include the claim file, claim-<id>.json.");
  }
  const claimFile = claims[0];
  let claim;
  try {
    claim = JSON.parse(await claimFile.text());
  } catch {
    throw new Error(`${claimFile.name} isn't valid JSON.`);
  }
  const listed: string[] = (claim.attachments ?? []).map((a: { file: string }) => a.file);
  const files: Picked["files"] = [];
  const missing: string[] = [];
  for (const path of listed) {
    const match =
      chosen.find((f) => relative(f) === path) ??
      chosen.filter((f) => f.name === path.split("/").pop()).reduce<File | undefined>((one, f, _, all) => (all.length === 1 ? f : one), undefined);
    if (match) files.push({ name: path, file: match });
    else missing.push(path);
  }
  const used = new Set([claimFile, ...files.map((f) => f.file)]);
  const ignored = chosen.filter((f) => !used.has(f)).map(relative);
  return { claim, claimFile, files, missing, ignored };
}

const OUTCOME_WORDS: Record<string, { text: string; tone: string }> = {
  ACCEPTED: { text: "Accepted: the claim is in the pipeline", tone: "ok" },
  DUPLICATE: { text: "Already lodged: this exact claim was received before", tone: "warn" },
  CONFLICT: { text: "Refused: a different claim with this id was lodged before", tone: "bad" },
  REJECTED: { text: "Refused by intake", tone: "bad" },
};

export function UploadClaim({ onClose }: { onClose: () => void }) {
  const [picked, setPicked] = useState<Picked | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [folder, setFolder] = useState("");
  const [result, setResult] = useState<IntakeResult | null>(null);
  const [waited, setWaited] = useState(false);

  const choose = async (list: FileList | null) => {
    setError("");
    setPicked(null);
    if (!list?.length) return;
    try {
      setPicked(await pick(Array.from(list)));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const upload = async () => {
    if (!picked) return;
    setBusy(true);
    setError("");
    try {
      const all = [...picked.files, { name: picked.claimFile.name, file: picked.claimFile }];
      const signed = await api.uploadClaim({
        claim_id: picked.claim.claim_id,
        files: all.map((f) => ({ name: f.name, size: f.file.size })),
      });
      const byName = new Map(all.map((f) => [f.name, f.file]));
      // In the order given: attachments first, the claim JSON (which starts intake) last.
      for (const link of signed.uploads) await sendFile(link, byName.get(link.name)!);
      setFolder(signed.folder);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  // After uploading, follow intake's decision on the claim file for up to a minute.
  useEffect(() => {
    if (!folder || !picked) return;
    let tries = 0;
    const timer = setInterval(async () => {
      tries += 1;
      try {
        const found = (await api.uploadResult(folder)).find((r) => r.source.endsWith(`/${picked.claimFile.name}`));
        if (found) {
          setResult(found);
          clearInterval(timer);
        }
      } catch {
        // Try again next tick.
      }
      if (tries >= 20) {
        setWaited(true);
        clearInterval(timer);
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [folder, picked]);

  const claim = picked?.claim;
  const words = result ? OUTCOME_WORDS[result.outcome] ?? { text: result.outcome, tone: "" } : null;
  return (
    <Dialog title="Upload a claim" onClose={onClose}>
      <p className="muted">
        Choose the claim's folder, or its claim-&lt;id&gt;.json and attachments together. The attachments are sent first and
        the claim file last, which starts intake.
      </p>
      {!folder && (
        <div className="row">
          <label className="file-button">
            Choose folder
            {/* @ts-expect-error webkitdirectory is supported by every current browser but not typed */}
            <input type="file" webkitdirectory="" onChange={(e) => choose(e.target.files)} />
          </label>
          <label className="file-button">
            Choose files
            <input type="file" multiple onChange={(e) => choose(e.target.files)} />
          </label>
        </div>
      )}
      {claim && (
        <div className="card pad summary">
          <div className="kv">
            <div>Claim</div>
            <div className="mono">{claim.claim_id ?? "—"}</div>
            <div>Policy</div>
            <div className="mono">{claim.policy_id ?? "—"}</div>
            <div>Event</div>
            <div>
              {claim.incident?.event_type ?? "—"} on {claim.incident?.date_time ?? "—"}
            </div>
            <div>Amount</div>
            <div>{money(claim.claimed_amount_aud)}</div>
            <div>Attachments</div>
            <div>
              {picked!.files.map((f) => (
                <div key={f.name}>✓ {f.name}</div>
              ))}
              {picked!.missing.map((name) => (
                <div key={name} className="bad-text">
                  ✗ {name} (not chosen)
                </div>
              ))}
              {!picked!.files.length && !picked!.missing.length && <span className="muted">none</span>}
            </div>
          </div>
          {picked!.ignored.length > 0 && (
            <p className="faint note">Not listed in the claim, so not uploaded: {picked!.ignored.join(", ")}</p>
          )}
        </div>
      )}
      {picked && picked.missing.length > 0 && (
        <div className="error">The claim lists attachments you haven't chosen. Choose the whole claim folder.</div>
      )}
      {error && <div className="error">{error}</div>}
      {folder && !result && !waited && <div className="note">Uploaded. Waiting for intake…</div>}
      {folder && waited && !result && (
        <div className="note warn">Intake hasn't answered yet. The claim will appear in the list once it is accepted.</div>
      )}
      {result && words && (
        <div className={`result ${words.tone}`}>
          <Chip value={result.outcome} tone={words.tone} /> {words.text}
          {result.reasons?.length > 0 && (
            <ul>
              {result.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
          {result.outcome === "ACCEPTED" && result.claim_id && (
            <div>
              <a href={`#/claims/${result.claim_id}`} onClick={onClose}>
                Follow {result.claim_id} →
              </a>
            </div>
          )}
        </div>
      )}
      <div className="row actions">
        <span className="spacer" />
        <button onClick={onClose}>{folder ? "Close" : "Cancel"}</button>
        {!folder && (
          <button className="primary" onClick={upload} disabled={busy || !picked || picked.missing.length > 0}>
            {busy ? "Uploading…" : "Upload"}
          </button>
        )}
      </div>
    </Dialog>
  );
}
