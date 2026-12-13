import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { getImportReport, getMappingFields, uploadFile, type ImportReport, type MappingField } from "../api/imports";
import { DropZone } from "../components/DropZone";
import { FileCard } from "../components/FileCard";
import { formatPeriod } from "../labels";

/** Step 1 of the flow: upload both sides, confirm mapping, review the import report. */
export function RunImportPage() {
  const runId = Number(useParams().runId);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [fields, setFields] = useState<MappingField[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    getImportReport(runId, controller.signal)
      .then((loaded) => {
        setReport(loaded);
        setError(null);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setError(err instanceof ApiError ? err.message : "Could not load this reconciliation.");
      });
    return () => controller.abort();
  }, [runId, version]);

  useEffect(() => {
    const controller = new AbortController();
    getMappingFields(controller.signal)
      .then(setFields)
      .catch(() => {
        /* mapping editor falls back to showing no fields */
      });
    return () => controller.abort();
  }, []);

  if (error) {
    return (
      <p className="error" role="alert">
        {error}
      </p>
    );
  }
  if (!report) return <p className="muted">Loading…</p>;

  const { run, files, totals } = report;
  const registers = files.filter((f) => f.kind === "PURCHASE_REGISTER");
  const portals = files.filter((f) => f.kind === "GSTR2B");

  return (
    <section>
      <h1>
        Import · {formatPeriod(run.return_period)}
        {run.version > 1 && ` (version ${run.version})`}
      </h1>
      <p className="muted">GSTIN {run.buyer_gstin}</p>

      <div className="dropzones">
        <DropZone
          title="Purchase Register"
          hint={
            registers.length
              ? `Uploading another file replaces ${registers[registers.length - 1]!.original_name}.`
              : "Export from Tally, SAP or Excel: .xlsx, .xls, .csv or Tally .xml"
          }
          accept=".xlsx,.xls,.csv,.xml"
          onFile={async (file) => {
            await uploadFile(run.id, "PURCHASE_REGISTER", file);
            refresh();
          }}
        />
        <DropZone
          title="GSTR-2B / IMS"
          hint={
            portals.length
              ? `Uploading another file replaces ${portals[portals.length - 1]!.original_name}.`
              : "JSON downloaded from the GST portal"
          }
          accept=".json"
          onFile={async (file) => {
            await uploadFile(run.id, "GSTR2B", file);
            refresh();
          }}
        />
      </div>

      <div className="card import-status" aria-live="polite">
        <strong>{totals.books_invoices}</strong> invoice(s) from your books · <strong>{totals.portal_invoices}</strong>{" "}
        from the portal
        {totals.invalid_rows > 0 && <span className="bad"> · {totals.invalid_rows} row(s) not imported</span>}
        <div>
          {report.ready_for_matching ? (
            <span className="good">
              Both sides are imported. <Link to={`/runs/${run.id}/reconciliation`}>Go to matching</Link>
            </span>
          ) : (
            <span className="muted">
              {registers.length === 0 && "Upload your Purchase Register. "}
              {portals.length === 0 && "Upload the GSTR-2B / IMS file. "}
              {totals.files_needing_mapping.length > 0 && "Finish the column mapping. "}
            </span>
          )}
        </div>
      </div>

      {files.map((file) => (
        <FileCard key={file.id} runId={run.id} file={file} fields={fields} onChanged={refresh} />
      ))}
    </section>
  );
}
