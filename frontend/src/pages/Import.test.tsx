import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { ImportReport, MappingField, SourceFile } from "../api/imports";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const RUN = {
  id: 7,
  buyer_gstin: "27ZZZCB0001B1Z1",
  return_period: "2026-11",
  version: 1,
  previous_run_id: null,
  status: "IMPORTED",
  created_at: "2026-12-12T00:00:00Z",
};

const FIELDS: MappingField[] = [
  { name: "supplier_gstin", label: "Supplier GSTIN", required: true },
  { name: "invoice_no", label: "Invoice number", required: true },
  { name: "cess", label: "Cess", required: false },
];

function file(overrides: Partial<SourceFile>): SourceFile {
  return {
    id: 1,
    kind: "PURCHASE_REGISTER",
    original_name: "books.csv",
    file_format: "CSV",
    size_bytes: 100,
    status: "PARSED",
    sheet_name: null,
    header_row: 1,
    encoding: "utf-8",
    delimiter: ",",
    mapping: {},
    options: {},
    mapping_confirmed: false,
    replaced_by_id: null,
    uploaded_at: "2026-12-12T00:00:00Z",
    report: {},
    ...overrides,
  };
}

function report(files: SourceFile[], ready = false): ImportReport {
  return {
    run: RUN,
    files,
    replaced_files: [],
    totals: {
      books_invoices: 3,
      portal_invoices: 0,
      invalid_rows: 1,
      files_needing_mapping: files.filter((f) => f.status === "NEEDS_MAPPING").map((f) => f.id),
      unconfirmed_mappings: [],
    },
    ready_for_matching: ready,
  };
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("Import flow", () => {
  it("starts a reconciliation and opens its import page", async () => {
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs": [],
      "POST /api/runs": { status: 201, body: RUN },
      "GET /api/runs/7/import-report": report([]),
      "GET /api/import/fields": FIELDS,
    });
    renderAt("/");

    fireEvent.change(screen.getByLabelText("Month"), {
      target: { value: "2026-11" },
    });
    fireEvent.change(screen.getByLabelText("Your GSTIN"), {
      target: { value: "27zzzcb0001b1z1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));

    expect(await screen.findByRole("heading", { name: /Import · November 2026/ })).toBeInTheDocument();
    const created = calls.find((c) => c.key === "POST /api/runs");
    expect(JSON.parse(String(created?.init?.body))).toEqual({
      return_period: "2026-11",
      buyer_gstin: "27ZZZCB0001B1Z1",
    });
    expect(screen.getByText("Upload your Purchase Register.", { exact: false })).toBeInTheDocument();
  });

  it("shows a server error when the run cannot be created", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs": [],
      "POST /api/runs": {
        status: 422,
        body: {
          error: {
            code: "GSTIN_INVALID",
            message: "The buyer GSTIN is not valid.",
          },
        },
      },
    });
    renderAt("/");
    fireEvent.change(screen.getByLabelText("Your GSTIN"), {
      target: { value: "BAD" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The buyer GSTIN is not valid.");
  });

  it("shows invalid rows in plain language and confirms a mapping", async () => {
    const needsMapping = file({
      status: "NEEDS_MAPPING",
      mapping: { supplier_gstin: "Vendor Code" },
      report: {
        headers: ["Vendor Code", "Bill Ref"],
        preview: [{ row: 2, cells: ["27ZZZCA0001A1Z4", "INV-1"] }],
        missing_required: ["invoice_no"],
        header_row: 1,
      },
    });
    const withInvalid = file({
      id: 2,
      original_name: "tally.xlsx",
      report: {
        counts: { invoices: 3, invalid: 1 },
        invalid_rows: [
          {
            ref: "Purchase Register!11",
            reason: "GSTIN_INVALID",
            reasons: ["GSTIN_INVALID"],
            values: { invoice_no: "IH-3006" },
          },
        ],
      },
    });
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/import-report": report([needsMapping, withInvalid]),
      "GET /api/import/fields": FIELDS,
      "PUT /api/runs/7/column-mapping": file({
        status: "PARSED",
        mapping_confirmed: true,
      }),
    });
    renderAt("/runs/7/import");

    expect(await screen.findByText("Supplier GSTIN is not valid")).toBeInTheDocument();
    expect(screen.getByText("IH-3006")).toBeInTheDocument();
    expect(screen.getByText("Needs column mapping")).toBeInTheDocument();
    expect(screen.getByText("Still to map: Invoice number.")).toBeInTheDocument();

    fireEvent.change(await screen.findByLabelText("Invoice number"), {
      target: { value: "Bill Ref" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm mapping and import" }));

    await waitFor(() => expect(calls.some((c) => c.key === "PUT /api/runs/7/column-mapping")).toBe(true));
    const put = calls.find((c) => c.key === "PUT /api/runs/7/column-mapping");
    expect(JSON.parse(String(put?.init?.body))).toMatchObject({
      file_id: 1,
      mapping: { supplier_gstin: "Vendor Code", invoice_no: "Bill Ref" },
      header_row: 1,
      save_template: false,
    });
  });

  it("shows why an upload was refused", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/import-report": report([]),
      "GET /api/import/fields": FIELDS,
      "POST /api/runs/7/files": {
        status: 422,
        body: {
          error: {
            code: "WRONG_SLOT",
            message: "This looks like a GSTR-2B / IMS file. Drop it in the GSTR-2B / IMS box instead.",
          },
        },
      },
    });
    renderAt("/runs/7/import");
    const input = await screen.findByLabelText("Purchase Register file");
    fireEvent.change(input, {
      target: { files: [new File(["{}"], "gstr2b.json")] },
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Drop it in the GSTR-2B / IMS box");
  });
});
