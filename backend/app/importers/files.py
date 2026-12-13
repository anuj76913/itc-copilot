"""File checks before parsing, and storage under generated IDs (arch 6.1 "File checks").

Edge cases: IMP-01 (empty), IMP-02 (wrong slot), IMP-07 (protected / macros),
IMP-14 (size), IMP-27 and SEC-01 (zip bombs, unsafe content), SEC-03 (file names).
"""

import hashlib
import io
import uuid
import zipfile
from pathlib import Path

OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
ZIP_MAGIC = b"PK\x03\x04"

FORMATS = {".csv": "CSV", ".xlsx": "XLSX", ".xls": "XLS", ".json": "JSON", ".xml": "XML"}
MACRO_EXTENSIONS = {".xlsm", ".xlsb", ".xltm", ".xlam"}
KIND_FORMATS = {"PURCHASE_REGISTER": {"CSV", "XLSX", "XLS", "XML"}, "GSTR2B": {"JSON"}}
KIND_LABELS = {"PURCHASE_REGISTER": "Purchase Register", "GSTR2B": "GSTR-2B / IMS"}

MAX_ZIP_ENTRIES = 5_000
MAX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200


class FileRejected(Exception):
    """The upload is refused. ``code`` and ``message`` go back to the user."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_zip(data: bytes) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise FileRejected("FILE_DAMAGED", "The file is damaged. Export it again.") from exc
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise FileRejected("UNSAFE_FILE", "The file has an unusual structure and was refused.")
    total = 0
    for info in infos:
        total += info.file_size
        ratio = info.file_size / info.compress_size if info.compress_size else 0
        if ratio > MAX_COMPRESSION_RATIO and info.file_size > 10 * 1024 * 1024:
            raise FileRejected("UNSAFE_FILE", "The file expands to an unsafe size and was refused.")
        if info.filename.lower().endswith("vbaproject.bin"):
            raise FileRejected(
                "MACRO_WORKBOOK",
                "Workbooks with macros are not accepted. Save the file as .xlsx and upload again.",
            )
    if total > MAX_UNCOMPRESSED_BYTES:
        raise FileRejected("UNSAFE_FILE", "The file expands to an unsafe size and was refused.")


def check_upload(filename: str, data: bytes, kind: str, max_upload_mb: int) -> str:
    """Return the file format (CSV, XLSX, XLS, JSON) or raise FileRejected."""
    extension = Path(filename).suffix.lower()
    if extension in MACRO_EXTENSIONS:
        raise FileRejected(
            "MACRO_WORKBOOK",
            "Workbooks with macros are not accepted. Save the file as .xlsx and upload again.",
        )
    file_format = FORMATS.get(extension)
    if file_format is None:
        raise FileRejected(
            "INVALID_FILE_TYPE",
            "Only .csv, .xlsx, .xls, .json and Tally .xml files are accepted.",
        )
    if len(data) > max_upload_mb * 1024 * 1024:
        raise FileRejected(
            "FILE_TOO_LARGE", f"The file is larger than {max_upload_mb} MB.", status_code=413
        )
    if not data.strip():
        raise FileRejected("EMPTY_FILE", "No invoices found: the file is empty.")

    if file_format not in KIND_FORMATS[kind]:
        sniffed = "GSTR2B" if file_format == "JSON" else "PURCHASE_REGISTER"
        if sniffed != kind:
            raise FileRejected(
                "WRONG_SLOT",
                f"This looks like a {KIND_LABELS[sniffed]} file. "
                f"Drop it in the {KIND_LABELS[sniffed]} box instead.",
            )
    if file_format == "XLSX":
        if data.startswith(OLE_MAGIC):
            raise FileRejected(
                "PASSWORD_PROTECTED",
                "The workbook is password-protected. Remove the password and upload again.",
            )
        if not data.startswith(ZIP_MAGIC):
            raise FileRejected("FILE_DAMAGED", "The file is damaged. Export it again.")
        _check_zip(data)
    if file_format == "XLS" and not data.startswith(OLE_MAGIC):
        raise FileRejected("FILE_DAMAGED", "The file is not a valid .xls workbook.")
    return file_format


class FileStorage:
    """Stores raw uploads unchanged under a generated ID (never the user's file name)."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir

    def save(self, data: bytes) -> str:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        storage_id = uuid.uuid4().hex
        (self.base_dir / storage_id).write_bytes(data)
        return storage_id

    def load(self, storage_id: str) -> bytes:
        if not storage_id.isalnum():
            raise FileNotFoundError(storage_id)
        return (self.base_dir / storage_id).read_bytes()
