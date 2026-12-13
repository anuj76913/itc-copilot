import { useRef, useState } from "react";

import { ApiError } from "../api/client";
import { replaceFile, type MappingField, type SourceFile } from "../api/imports";
import { FILE_STATUS, label } from "../labels";
import { MappingEditor } from "./MappingEditor";
import { ReportTables } from "./ReportTables";

interface Props {
  runId: number;
  file: SourceFile;
  fields: MappingField[];
  onChanged: () => void;
}

export function FileCard({ runId, file, fields, onChanged }: Props) {
  const isRegister = file.kind === "PURCHASE_REGISTER";
  const needsMapping = file.status === "NEEDS_MAPPING";
  const [showMapping, setShowMapping] = useState(needsMapping);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const counts = file.report.counts ?? {};
  const portal = file.report.portal;

  async function replace(chosen: File | undefined) {
    if (!chosen) return;
    setError(null);
    try {
      await replaceFile(runId, file.id, chosen);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not replace the file.");
    }
  }

  return (
    <article className="file-card" aria-label={file.original_name}>
      <header className="file-card__header">
        <div>
          <h3>{file.original_name}</h3>
          <span className="muted">
            {isRegister ? "Purchase Register" : "GSTR-2B / IMS"} · {file.file_format}
            {file.sheet_name && ` · sheet "${file.sheet_name}"`}
            {file.header_row && ` · headings on row ${file.header_row}`}
          </span>
        </div>
        <span className={`chip ${needsMapping ? "chip--amber" : "chip--green"}`}>
          {label(FILE_STATUS, file.status)}
        </span>
      </header>

      {!needsMapping && (
        <p className="file-card__counts">
          <strong>{counts.invoices ?? 0}</strong> invoice(s) imported
          {(counts.invalid ?? 0) > 0 && (
            <>
              {" · "}
              <span className="bad">{counts.invalid} not imported</span>
            </>
          )}
          {(counts.not_applicable ?? 0) > 0 && ` · ${counts.not_applicable} not applicable for ITC`}
          {portal && ` · period ${portal.period}`}
        </p>
      )}
      {isRegister && !needsMapping && !file.mapping_confirmed && (
        <p className="notice">Columns were matched automatically. Check the mapping before matching starts.</p>
      )}
      {file.report.template && <p className="muted">Used saved mapping "{file.report.template.name}".</p>}
      {file.report.notes?.map((note) => (
        <p className="notice" key={note}>
          {note}
        </p>
      ))}

      <ReportTables report={file.report} />

      <div className="file-card__actions">
        {isRegister && (
          <button type="button" className="button--secondary" onClick={() => setShowMapping((v) => !v)}>
            {showMapping ? "Hide column mapping" : "Check column mapping"}
          </button>
        )}
        <button type="button" className="button--secondary" onClick={() => input.current?.click()}>
          Replace with corrected file
        </button>
        <input
          ref={input}
          type="file"
          hidden
          aria-label={`Replace ${file.original_name}`}
          onChange={(e) => void replace(e.target.files?.[0])}
        />
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {isRegister && showMapping && (
        <MappingEditor
          runId={runId}
          file={file}
          fields={fields}
          onSaved={() => {
            onChanged();
          }}
        />
      )}
    </article>
  );
}
