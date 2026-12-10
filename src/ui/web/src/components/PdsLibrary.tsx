import { api, openPdsPdf, type PdsRow } from "../api";
import { Chip, Failed, ago, useLoad } from "./common";

// Ingestion's statuses in words a reader expects.
const STATUS: Record<string, { text: string; tone: string }> = {
  RECEIVED: { text: "Building", tone: "info" },
  BUNDLED: { text: "Building conditions", tone: "info" },
  READY: { text: "Ready", tone: "ok" },
  FAILED: { text: "Failed", tone: "bad" },
};

// Every PDS the pipeline knows: its status, when, and the PDF. Refreshes while one is building.
export function PdsLibrary() {
  const { data, error } = useLoad(api.pds, [], 10000);
  return (
    <section className="library">
      <div className="row section-head">
        <h2>PDS library</h2>
        <span className="muted">every PDS uploaded for ingestion</span>
      </div>
      <Failed error={error} />
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>PDS</th>
              <th>Product</th>
              <th>Status</th>
              <th>Exclusions</th>
              <th>Uploaded</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {(data ?? []).map((row) => (
              <Row key={row.pds_id} row={row} />
            ))}
            {data && data.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">
                  No PDS has been uploaded yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Row({ row }: { row: PdsRow }) {
  const status = STATUS[row.status] ?? { text: row.status, tone: "" };
  return (
    <>
      <tr>
        <td className="mono">{row.pds_id}</td>
        <td>{row.product === "motor" ? "Motor" : row.product === "home" ? "Home" : row.product}</td>
        <td>
          <Chip value={status.text} tone={status.tone} />
        </td>
        <td>{row.exclusions ?? ""}</td>
        <td className="muted" title={row.received_at ?? ""}>
          {row.adopted ? "before ingestion existed" : ago(row.received_at)}
          {row.uploaded_by && <> by {row.uploaded_by}</>}
        </td>
        <td>
          <button onClick={() => openPdsPdf(row.pds_id)}>Open PDF</button>
        </td>
      </tr>
      {row.status === "FAILED" && row.problems.length > 0 && (
        <tr className="problems">
          <td colSpan={6}>
            <b>Why it failed:</b>
            <ul>
              {row.problems.slice(0, 8).map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
            {row.problems.length > 8 && <span className="muted">and {row.problems.length - 8} more. </span>}
            <span className="muted">Fix the file and upload it again with the same id.</span>
          </td>
        </tr>
      )}
    </>
  );
}
