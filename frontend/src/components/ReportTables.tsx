import type { FileReport } from "../api/imports";
import { label, ROW_REASONS, WARNINGS } from "../labels";

/** Rows that were not imported, or imported with a warning (arch 10 import report). */
export function ReportTables({ report }: { report: FileReport }) {
  const invalid = report.invalid_rows ?? [];
  const leftOut = report.left_out_rows ?? [];
  const skipped = report.skipped_rows ?? [];
  const warnings = report.warnings ?? [];

  return (
    <div className="report-tables">
      {invalid.length > 0 && (
        <details open>
          <summary className="bad">
            {invalid.length} row(s) not imported: fix them in the file and upload it again
          </summary>
          <table className="table">
            <thead>
              <tr>
                <th>Row</th>
                <th>Problem</th>
                <th>Invoice no.</th>
                <th>Supplier GSTIN</th>
              </tr>
            </thead>
            <tbody>
              {invalid.map((row) => (
                <tr key={row.ref}>
                  <td>{row.ref}</td>
                  <td>{row.reasons.map((r) => label(ROW_REASONS, r)).join("; ")}</td>
                  <td>{row.values.invoice_no ?? ""}</td>
                  <td>{row.values.supplier_gstin ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
      {warnings.length > 0 && (
        <details>
          <summary>{warnings.length} warning(s): imported, but worth a look</summary>
          <table className="table">
            <tbody>
              {warnings.map((w, i) => (
                <tr key={`${w.ref}-${w.code}-${i}`}>
                  <td>{w.ref}</td>
                  <td>{label(WARNINGS, w.code)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
      {leftOut.length > 0 && (
        <details>
          <summary>{leftOut.length} row(s) left out (other GSTIN of your business)</summary>
          <ul>
            {leftOut.map((r) => (
              <li key={r.ref}>
                {r.ref}: {label(ROW_REASONS, r.reason)}
              </li>
            ))}
          </ul>
        </details>
      )}
      {skipped.length > 0 && (
        <details>
          <summary>{skipped.length} row(s) skipped (titles, blanks, totals)</summary>
          <ul>
            {skipped.map((r) => (
              <li key={r.ref}>
                {r.ref}: {label(ROW_REASONS, r.reason)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
