import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { documentsApi, type DocumentDetail, type DocumentRow } from "../services/api";

const STATUS: Record<string, string> = {
  queued: "Queued",
  processing: "Processing",
  running: "Processing",
  retrying: "Retrying",
  completed: "Completed",
  succeeded: "Completed",
  failed: "Failed",
  waiting: "Waiting for setup",
};

const FIELDS: [string, string][] = [
  ["invoice_number", "Invoice number"],
  ["invoice_date", "Invoice date"],
  ["due_date", "Due date"],
  ["po_number", "PO number"],
  ["supplier_name", "Supplier"],
  ["supplier_gstin", "Supplier GSTIN"],
  ["supplier_address", "Supplier address"],
  ["supplier_state", "Supplier state"],
  ["buyer_name", "Buyer"],
  ["buyer_gstin", "Buyer GSTIN"],
  ["buyer_address", "Buyer address"],
  ["buyer_state", "Buyer state"],
  ["currency", "Currency"],
  ["taxable_amount", "Taxable amount"],
  ["discount", "Discount"],
  ["cgst", "CGST"],
  ["sgst", "SGST"],
  ["igst", "IGST"],
  ["cess", "Cess"],
  ["round_off", "Round-off"],
  ["total", "Total"],
];

const busy = (status: string) => status === "queued" || status === "processing";

export default function Documents({ canUpload, pollMs = 3000 }: { canUpload: boolean; pollMs?: number }) {
  const [rows, setRows] = useState<DocumentRow[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [link, setLink] = useState<{ id: string; url: string } | null>(null);
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(false);

  // The message a failed refresh put up, so only that message is cleared when one works.
  const refreshError = useRef("");
  const report = (problem: unknown) => setError((problem as Error).message);

  const refresh = useCallback(async () => {
    try {
      setRows(await documentsApi.list());
      // A message from an earlier failed refresh is stale once a refresh works.
      const mine = refreshError.current;
      refreshError.current = "";
      if (mine) setError((current) => (current === mine ? "" : current));
    } catch (problem) {
      refreshError.current = (problem as Error).message;
      report(problem);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Poll only while something is still being worked on.
  const working = rows?.some((r) => busy(r.status)) ?? false;
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(refresh, pollMs);
    return () => clearInterval(timer);
  }, [working, refresh, pollMs]);

  // Reload the open document when it is chosen or its status changes.
  const selectedStatus = rows?.find((r) => r.id === selected)?.status;
  useEffect(() => {
    if (!selected) return;
    let current = true;
    documentsApi.get(selected).then((found) => current && setDetail(found), report);
    return () => {
      current = false;
    };
  }, [selected, selectedStatus]);

  useEffect(() => {
    if (!selected) return;
    let current = true;
    const load = () =>
      documentsApi.fileLink(selected).then(({ url }) => current && setLink({ id: selected, url }), report);
    load();
    // Links expire after five minutes.
    const timer = setInterval(load, 4 * 60 * 1000);
    return () => {
      current = false;
      clearInterval(timer);
    };
  }, [selected]);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const input = form.elements.namedItem("files") as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    if (files.length === 0) return;
    setError("");
    setUploading(true);
    try {
      const result = await documentsApi.upload(files);
      setError(result.rejected.map((r) => `${r.filename}: ${r.reason}`).join("\n"));
      form.reset();
      await refresh();
    } catch (problem) {
      report(problem);
    } finally {
      setUploading(false);
    }
  }

  async function retry(id: string) {
    setError("");
    try {
      await documentsApi.retry(id);
      await refresh();
      setDetail(await documentsApi.get(id));
    } catch (problem) {
      report(problem);
    }
  }

  const shown = detail && detail.document.id === selected ? detail : null;

  return (
    <section>
      {canUpload && (
        <form className="upload" onSubmit={upload}>
          <label>
            Invoice files
            <input type="file" name="files" multiple accept=".pdf,.png,.jpg,.jpeg" />
          </label>
          <button type="submit" disabled={uploading}>
            Upload
          </button>
          <small>PDF, PNG or JPEG. Up to 10 MB and 20 pages each, 20 files at a time.</small>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {rows?.length === 0 && <p>No documents yet.</p>}
      {rows && rows.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>File</th>
              <th>Status</th>
              <th>Uploaded</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>
                  <button type="button" className="link" onClick={() => setSelected(row.id)}>
                    {row.filename}
                  </button>
                </td>
                <td>
                  {STATUS[row.status] ?? row.status}
                  {row.error && <small> {row.error}</small>}
                </td>
                <td>{new Date(row.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {shown && (
        <article>
          <h2>{shown.document.filename}</h2>
          {link?.id === selected && (
            <a href={link.url} target="_blank" rel="noreferrer">
              Open original
            </a>
          )}
          {canUpload && (shown.document.status === "failed" || shown.document.status === "waiting") && (
            <button type="button" onClick={() => retry(shown.document.id)}>
              Process again
            </button>
          )}
          {shown.invoice && (
            <>
              <h3>Extracted fields</h3>
              <p>
                <small>Read by AI and not yet checked. Compare with the original.</small>
              </p>
              <dl>
                {FIELDS.filter(([key]) => shown.invoice![key] != null).map(([key, label]) => (
                  <div key={key}>
                    <dt>{label}</dt>
                    <dd>{String(shown.invoice![key])}</dd>
                  </div>
                ))}
              </dl>
              {shown.invoice.items.length > 0 && (
                <table>
                  <thead>
                    <tr>
                      <th>Description</th>
                      <th>Quantity</th>
                      <th>Unit price</th>
                      <th>Line total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.invoice.items.map((item) => (
                      <tr key={item.line_number}>
                        <td>{item.description}</td>
                        <td>{item.quantity}</td>
                        <td>{item.unit_price}</td>
                        <td>{item.line_total}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </>
          )}
          <h3>Processing history</h3>
          <ul>
            {shown.jobs.map((job) => (
              <li key={job.id}>
                {new Date(job.created_at).toLocaleString()}: {STATUS[job.status] ?? job.status} (attempts: {job.attempts})
                {job.error && ` — ${job.error}`}
              </li>
            ))}
          </ul>
        </article>
      )}
    </section>
  );
}
