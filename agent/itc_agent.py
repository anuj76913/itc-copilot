"""ITC Copilot pickup agent (Phase 8): sends Tally / SAP exports to ITC Copilot.

Runs on the computer that has Tally or the export folder. Python 3.10+ standard library only.

    set ITC_URL=https://itc.example.com        (or export ITC_URL=... on Linux/macOS)
    set ITC_TOKEN=itc_...                       (an import token from Settings)

    python itc_agent.py ping
    python itc_agent.py upload "Purchase Register Nov.xlsx" --gstin 27ZZZCB0001B1Z1 --period 2026-11
    python itc_agent.py watch "D:/Exports" --gstin 27ZZZCB0001B1Z1 --match
    python itc_agent.py tally --gstin 27ZZZCB0001B1Z1 --period 2026-11 --match

The token is read from ITC_TOKEN (or --token) and never printed. Plain http is refused except
to this computer (localhost). Schedule `watch` or `tally` with Task Scheduler or cron.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from calendar import monthrange
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

VERSION = "1.0"
EXTENSIONS = {".csv", ".xlsx", ".xls", ".json", ".xml"}
STATE_FILE = ".itc-agent-state.json"
PERIOD_IN_NAME = (
    re.compile(r"(20\d\d)[-_. ]?(0[1-9]|1[0-2])(?!\d)"),  # 2026-11, 202611
    re.compile(r"(?<!\d)(0[1-9]|1[0-2])[-_. ]?(20\d\d)"),  # 11-2026, 112026
)


class AgentError(Exception):
    pass


class Client:
    def __init__(
        self, url: str, token: str, allow_http: bool = False, timeout: float = 120
    ) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise AgentError(f"ITC_URL must look like https://itc.example.com (got {url!r})")
        local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme == "http" and not (local or allow_http):
            raise AgentError("Refusing to send the import token over plain http. Use https.")
        if not token.startswith("itc_"):
            raise AgentError("ITC_TOKEN is missing or is not an import token (itc_...).")
        self.base = url.rstrip("/")
        self._token = token
        self.timeout = timeout

    def _request(
        self, method: str, path: str, body: bytes | None = None, content_type: str | None = None
    ) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "User-Agent": f"itc-agent/{VERSION}",
        }
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
            self.base + path, data=body, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                return json.loads(response.read().decode("utf-8") or "{}")  # type: ignore[no-any-return]
        except urllib.error.HTTPError as exc:
            try:
                error = json.loads(exc.read().decode("utf-8")).get("error", {})
            except (ValueError, AttributeError):
                error = {}
            raise AgentError(
                f"{exc.code} {error.get('code', 'error')}: {error.get('message', exc.reason)}"
            ) from None
        except urllib.error.URLError as exc:
            raise AgentError(f"Cannot reach {self.base}: {exc.reason}") from None

    def ping(self) -> dict[str, Any]:
        return self._request("GET", "/api/auto-import/ping")

    def upload(self, name: str, data: bytes, **fields: Any) -> dict[str, Any]:
        boundary = uuid.uuid4().hex
        parts: list[bytes] = []
        for key, value in fields.items():
            if value is None or value is False:
                continue
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{'true' if value is True else value}\r\n".encode()
            )
        safe_name = name.replace('"', "").replace("\r", "").replace("\n", "")
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{safe_name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
            + data
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        return self._request(
            "POST", "/api/auto-import", b"".join(parts), f"multipart/form-data; boundary={boundary}"
        )


def period_from_name(name: str) -> str | None:
    for index, pattern in enumerate(PERIOD_IN_NAME):
        found = pattern.search(name)
        if found:
            year, month = found.groups() if index == 0 else found.groups()[::-1]
            return f"{year}-{month}"
    return None


def describe(result: dict[str, Any]) -> str:
    text = (
        f"{result['kind']} {result['period']} v{result['version']}: {result['result'].lower()}"
        f" (run {result['run_id']}"
    )
    if result.get("invoices") is not None:
        text += f", {result['invoices']} invoices"
    text += ")"
    if result.get("needs_mapping"):
        text += " - open ITC Copilot once to confirm the columns, and save the mapping"
    if result.get("match_status") == "MATCHED":
        text += " - matched"
    elif result.get("match_message"):
        text += f" - not matched yet: {result['match_message']}"
    return text


def upload_file(
    client: Client,
    path: Path,
    gstin: str | None,
    period: str | None,
    match: bool,
) -> dict[str, Any]:
    is_json = path.suffix.lower() == ".json"
    kind = "GSTR2B" if is_json else "PURCHASE_REGISTER"
    if not is_json:
        period = period or period_from_name(path.name)
        if not period or not gstin:
            raise AgentError(
                f"{path.name}: give --gstin and --period (or put the month in "
                "the file name, e.g. purchases_2026-11.xlsx)"
            )
    return client.upload(
        path.name,
        path.read_bytes(),
        kind=kind,
        buyer_gstin=gstin,
        period=None if is_json else period,
        match=match,
    )


def watch(
    client: Client,
    folder: Path,
    gstin: str | None,
    period: str | None,
    match: bool,
    once: bool,
    interval: int,
    state_path: Path | None = None,
) -> int:
    """Send new or changed export files; remember what was sent in a state file."""
    state_path = state_path or folder / STATE_FILE
    failures = 0
    while True:
        state: dict[str, str] = {}
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
        files = sorted(
            (
                p
                for p in folder.iterdir()
                # Skip hidden and temporary files (and this agent's own state file).
                if p.is_file()
                and p.suffix.lower() in EXTENSIONS
                and not p.name.startswith((".", "~$"))
                and p.resolve() != state_path.resolve()
            ),
            key=lambda p: (p.suffix.lower() == ".json", p.stat().st_mtime),  # registers first
        )
        for path in files:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if state.get(path.name) == digest:
                continue
            try:
                result = upload_file(client, path, gstin, period, match)
                print(f"{path.name}: {describe(result)}")
                state[path.name] = digest
            except AgentError as exc:
                failures += 1
                print(f"{path.name}: FAILED {exc}", file=sys.stderr)
            state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        if once:
            return 1 if failures else 0
        time.sleep(interval)


def tally_request(period: str, company: str | None) -> bytes:
    """Tally's XML-server request for the month's vouchers (Day Book), with ledger lines."""
    year, month = int(period[:4]), int(period[5:7])
    last = monthrange(year, month)[1]
    company_xml = f"<SVCURRENTCOMPANY>{_xml_escape(company)}</SVCURRENTCOMPANY>" if company else ""
    return (
        "<ENVELOPE><HEADER><TALLYREQUEST>Export Data</TALLYREQUEST></HEADER><BODY><EXPORTDATA>"
        "<REQUESTDESC><REPORTNAME>Day Book</REPORTNAME><STATICVARIABLES>"
        "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
        f"<SVFROMDATE>{year}{month:02d}01</SVFROMDATE><SVTODATE>{year}{month:02d}{last}</SVTODATE>"
        f"{company_xml}<EXPLODEFLAG>Yes</EXPLODEFLAG></STATICVARIABLES></REQUESTDESC>"
        "</EXPORTDATA></BODY></ENVELOPE>"
    ).encode()


def _xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fetch_from_tally(
    period: str, host: str, port: int, company: str | None, timeout: float = 300
) -> bytes:
    request = urllib.request.Request(
        f"http://{host}:{port}",
        data=tally_request(period, company),
        method="POST",
        headers={"Content-Type": "text/xml"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            data: bytes = response.read()
    except urllib.error.URLError as exc:
        raise AgentError(
            f"Cannot reach Tally at {host}:{port} ({exc.reason}). Is Tally open, "
            "with its XML server (F1 > Settings > Connectivity) on?"
        ) from None
    if b"VOUCHER" not in data.upper() and b"V\x00O\x00U\x00C\x00H\x00E\x00R" not in data.upper():
        raise AgentError("Tally returned no vouchers for that month (check the company and dates).")
    return data


def _client(args: argparse.Namespace) -> Client:
    url = args.url or os.environ.get("ITC_URL", "")
    token = args.token or os.environ.get("ITC_TOKEN", "")
    return Client(url, token, allow_http=args.allow_http)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="itc_agent", description="Send exports to ITC Copilot")
    parser.add_argument("--url", help="ITC Copilot address (default: ITC_URL)")
    parser.add_argument("--token", help="import token (default: ITC_TOKEN; prefer the variable)")
    parser.add_argument("--allow-http", action="store_true", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ping", help="check the address and token")
    up = sub.add_parser("upload", help="send one file")
    up.add_argument("file", type=Path)
    w = sub.add_parser("watch", help="send new or changed files from a folder")
    w.add_argument("folder", type=Path)
    w.add_argument("--once", action="store_true", help="check once and stop (for schedulers)")
    w.add_argument("--interval", type=int, default=300, help="seconds between checks")
    t = sub.add_parser("tally", help="fetch a month from Tally's XML server and send it")
    t.add_argument("--host", default="localhost")
    t.add_argument("--port", type=int, default=9000)
    t.add_argument("--company", help="Tally company name (default: the open company)")
    t.add_argument("--save", type=Path, help="also save the XML here")
    for p in (up, w, t):
        p.add_argument("--gstin", help="your GSTIN (needed for Purchase Registers)")
        p.add_argument("--period", help="month YYYY-MM (default for watch: from the file name)")
        p.add_argument("--match", action="store_true", help="run matching when both files are in")
    args = parser.parse_args(argv)
    try:
        client = _client(args)
        if args.command == "ping":
            info = client.ping()
            print(f"Connected to '{info['organisation']}' with token '{info['token']}'.")
            return 0
        if args.command == "upload":
            result = upload_file(
                client,
                args.file,
                args.gstin,
                args.period,
                args.match,
            )
            print(f"{args.file.name}: {describe(result)}")
            return 0
        if args.command == "watch":
            if not args.folder.is_dir():
                raise AgentError(f"{args.folder} is not a folder")
            return watch(
                client, args.folder, args.gstin, args.period, args.match, args.once, args.interval
            )
        if not args.period or not args.gstin:
            raise AgentError("tally needs --gstin and --period YYYY-MM")
        data = fetch_from_tally(args.period, args.host, args.port, args.company)
        if args.save:
            args.save.write_bytes(data)
        result = client.upload(
            f"tally-{args.period}.xml",
            data,
            kind="PURCHASE_REGISTER",
            buyer_gstin=args.gstin,
            period=args.period,
            match=args.match,
        )
        print(f"Tally {args.period}: {describe(result)}")
        return 0
    except AgentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
