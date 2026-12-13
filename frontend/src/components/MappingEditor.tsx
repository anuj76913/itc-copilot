import { useState, type FormEvent } from "react";

import { ApiError } from "../api/client";
import { saveMapping, type MappingField, type SourceFile, type TaxMode } from "../api/imports";

interface Props {
  runId: number;
  file: SourceFile;
  fields: MappingField[];
  onSaved: (file: SourceFile) => void;
}

const TAX_MODES: { value: TaxMode | ""; label: string }[] = [
  { value: "", label: "Automatic" },
  { value: "HEADS", label: "Separate IGST / CGST / SGST columns" },
  { value: "COMBINED", label: "One CGST + SGST column (split equally)" },
  { value: "TOTAL", label: "Only a total tax column" },
  { value: "RATE", label: "Only a tax rate column (compute tax)" },
];

/** Confirm or fix the column mapping of a Purchase Register (arch 6.1, 10). */
export function MappingEditor({ runId, file, fields, onSaved }: Props) {
  const report = file.report;
  const headers = report.headers ?? [];
  const [mapping, setMapping] = useState<Record<string, string>>(file.mapping);
  const [headerRow, setHeaderRow] = useState<number | "">(file.header_row ?? "");
  const [sheet, setSheet] = useState(file.sheet_name ?? "");
  const [taxMode, setTaxMode] = useState<TaxMode | "">(file.options.tax_mode ?? "");
  const [groupLines, setGroupLines] = useState(Boolean(file.options.group_lines));
  const [saveTemplate, setSaveTemplate] = useState(false);
  const [templateName, setTemplateName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const requiredMissing = fields.filter((f) => f.required && !mapping[f.name]).map((f) => f.label);

  function setField(name: string, header: string) {
    setMapping((current) => {
      const next = { ...current };
      if (header) next[name] = header;
      else delete next[name];
      return next;
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const saved = await saveMapping(runId, {
        file_id: file.id,
        mapping,
        sheet: sheet || null,
        header_row: headerRow === "" ? null : headerRow,
        options: { tax_mode: taxMode || null, group_lines: groupLines },
        save_template: saveTemplate,
        template_name: saveTemplate ? templateName || null : null,
      });
      setMapping(saved.mapping);
      setHeaderRow(saved.header_row ?? "");
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the mapping.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="mapping" onSubmit={(e) => void submit(e)} aria-label="Column mapping">
      <div className="mapping__row">
        {(report.sheets?.length ?? 0) > 1 && (
          <label>
            Sheet
            <select value={sheet} onChange={(e) => setSheet(e.target.value)}>
              {report.sheets?.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Header row
          <input
            type="number"
            min={1}
            value={headerRow}
            onChange={(e) => setHeaderRow(e.target.value ? Number(e.target.value) : "")}
          />
        </label>
        <label>
          Tax columns
          <select value={taxMode} onChange={(e) => setTaxMode(e.target.value as TaxMode | "")}>
            {TAX_MODES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={groupLines} onChange={(e) => setGroupLines(e.target.checked)} />
          One row per item (group into invoices)
        </label>
      </div>
      {report.header_guessed && (
        <p className="notice">
          We could not recognise the column headings. Check the header row and map the columns below.
        </p>
      )}

      <table className="table mapping__fields">
        <thead>
          <tr>
            <th>Field</th>
            <th>Column in your file</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((field) => (
            <tr key={field.name}>
              <td>
                {field.label}
                {field.required && <span className="required"> *</span>}
              </td>
              <td>
                <select
                  aria-label={field.label}
                  value={mapping[field.name] ?? ""}
                  onChange={(e) => setField(field.name, e.target.value)}
                >
                  <option value="">— not in file —</option>
                  {headers.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {(report.preview?.length ?? 0) > 0 && (
        <div className="preview">
          <h4>Preview</h4>
          <table className="table">
            <thead>
              <tr>
                <th>Row</th>
                {headers.map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {report.preview?.map((row) => (
                <tr key={row.row}>
                  <td>{row.row}</td>
                  {row.cells.map((cell, i) => (
                    <td key={i}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="mapping__row">
        <label className="checkbox">
          <input type="checkbox" checked={saveTemplate} onChange={(e) => setSaveTemplate(e.target.checked)} />
          Remember this mapping for files with the same columns
        </label>
        {saveTemplate && (
          <input
            placeholder="Template name, e.g. Tally purchase register"
            aria-label="Template name"
            value={templateName}
            onChange={(e) => setTemplateName(e.target.value)}
          />
        )}
      </div>
      {requiredMissing.length > 0 && <p className="notice">Still to map: {requiredMissing.join(", ")}.</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" disabled={busy}>
        {busy ? "Saving…" : "Confirm mapping and import"}
      </button>
    </form>
  );
}
