"""Check a real GSTR-2B / IMS JSON download against the parser (decision D3; Phase 7 pilot).

    uv run python -m scripts.check_gstr2b path/to/GSTR2B.json [--json]

Prints only the file's structure (key paths, value types, counts), which keys the parser
reads, the parser's outcome per section, and the distinct values of a few flag fields
(Y/N, document types). It never prints GSTINs, names, invoice numbers, dates or amounts,
so the report can be shared with the product team without sharing the customer's data.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

FLAG_KEYS = {"rev", "itcavl", "typ", "ntty", "rsn", "diffprcnt", "srctyp", "isamd", "pos"}


def parser_keys() -> set[str]:
    from app.importers.portal import KEYS_READ

    return set(KEYS_READ)


def walk(
    value: Any,
    path: str,
    types: dict[str, Counter[str]],
    counts: Counter[str],
    flags: dict[str, Counter[str]],
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            counts[child_path] += 1
            if key in FLAG_KEYS and isinstance(child, str | int | float):
                flags[key][str(child)[:10]] += 1
            walk(child, child_path, types, counts, flags)
        types[path or "(root)"]["object"] += 1
    elif isinstance(value, list):
        types[path]["list"] += 1
        for child in value:
            walk(child, f"{path}[]", types, counts, flags)
    else:
        types[path][type(value).__name__] += 1


def check(data: bytes) -> dict[str, Any]:
    from app.importers.canonical import RunContext
    from app.importers.files import FileRejected
    from app.importers.portal import GSTR2BJsonParser

    report: dict[str, Any] = {"bytes": len(data)}
    try:
        document = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        report["readable"] = False
        report["problem"] = f"not valid JSON ({type(exc).__name__})"
        return report
    report["readable"] = True
    types: dict[str, Counter[str]] = defaultdict(Counter)
    counts: Counter[str] = Counter()
    flags: dict[str, Counter[str]] = defaultdict(Counter)
    walk(document, "", types, counts, flags)
    known = parser_keys()
    leaf_keys = {p.rsplit(".", 1)[-1].rstrip("[]") for p in counts}
    report["key_paths"] = {
        p: {
            "seen": counts[p],
            "types": dict(types.get(p, {})),
            "read_by_parser": p.rsplit(".", 1)[-1].rstrip("[]") in known,
        }
        for p in sorted(counts)
    }
    report["keys_not_read"] = sorted(k for k in leaf_keys if k not in known)
    report["flag_values"] = {k: dict(v) for k, v in sorted(flags.items())}

    root = document.get("data", {}) if isinstance(document, dict) else {}
    docdata = root.get("docdata", {}) if isinstance(root, dict) else {}
    report["sections_in_file"] = (
        {k: len(v) if isinstance(v, list) else type(v).__name__ for k, v in docdata.items()}
        if isinstance(docdata, dict)
        else {}
    )
    buyer = str(root.get("gstin", "")) if isinstance(root, dict) else ""
    period = str(root.get("rtnprd", "")) if isinstance(root, dict) else ""
    if len(period) != 6 or not period.isdigit():
        report["parser"] = {"ok": False, "problem": "data.rtnprd is not MMYYYY"}
        return report
    ctx = RunContext(buyer, (int(period[2:]), int(period[:2])), date.today())
    try:
        result = GSTR2BJsonParser().parse(data, ctx)
    except FileRejected as exc:
        # The parser's message names a path and a problem, never a value.
        report["parser"] = {"ok": False, "code": exc.code, "problem": exc.message}
        return report
    report["parser"] = {
        "ok": True,
        "documents": len(result.invoices),
        "parsed_by_section": result.sections,
        "not_reconciled": result.not_reconciled,
        "document_types": dict(Counter(i.doc_type for i in result.invoices)),
        "reverse_charge": sum(1 for i in result.invoices if i.reverse_charge),
        "itc_not_available": sum(1 for i in result.invoices if not i.itc_available),
        "amendments": sum(1 for i in result.invoices if i.amends_invoice_no),
    }
    return report


def render(report: dict[str, Any]) -> str:
    lines = [f"File size: {report['bytes']:,} bytes"]
    if not report.get("readable"):
        return "\n".join([*lines, f"NOT READABLE: {report['problem']}"])
    parser = report.get("parser", {})
    lines.append("Parser: " + ("OK" if parser.get("ok") else f"FAILED - {parser.get('problem')}"))
    if parser.get("ok"):
        lines += [
            f"  documents: {parser['documents']}",
            f"  parsed by section: {parser['parsed_by_section']}",
            f"  listed, not reconciled: {parser['not_reconciled'] or 'none'}",
            f"  document types: {parser['document_types']}",
            f"  reverse charge: {parser['reverse_charge']}, ITC not available: "
            f"{parser['itc_not_available']}, amendments: {parser['amendments']}",
        ]
    lines.append(f"Sections in file: {report['sections_in_file']}")
    lines.append(f"Keys the parser does not read: {', '.join(report['keys_not_read']) or 'none'}")
    lines.append(f"Flag values: {report['flag_values']}")
    lines.append("Key paths (seen, types, read by parser):")
    for path, info in report["key_paths"].items():
        mark = "" if info["read_by_parser"] else "   <- not read"
        lines.append(f"  {path}: {info['seen']} {info['types']}{mark}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    parser = argparse.ArgumentParser(description="Check a GSTR-2B JSON against the parser")
    parser.add_argument("file", type=Path)
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    args = parser.parse_args(argv)
    report = check(args.file.read_bytes())
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0 if report.get("parser", {}).get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
