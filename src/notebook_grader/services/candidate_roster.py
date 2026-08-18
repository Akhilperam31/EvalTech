"""Validate and persist parent-container candidate rosters from Excel files."""

from __future__ import annotations

import io
import json
import posixpath
import re
import zipfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from ..repositories.container_repository import (
    ContainerNotFoundError,
    ContainerRepository,
)
from .container_service import (
    ContainerHierarchyError,
    ContainerValidationError,
    safe_artifact_filename,
)


_HEADERS = ("Name", "Employee ID", "Email", "LOB")
_COLUMN_REFERENCE = re.compile(r"^([A-Z]+)")
_MAX_ROWS = 5_000
_MAX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
_MAX_ARCHIVE_FILES = 200
_FIELD_NAMES = ("name", "employee_id", "email", "lob")
_FIELD_LIMITS = (200, 100, 320, 200)
_MAX_FOLDER_LISTING_BYTES = 2 * 1024 * 1024


class SubmissionSourceError(RuntimeError):
    """The configured submission folder could not be inspected safely."""


class _FolderLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.names: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((value for key, value in attrs if key.lower() == "href"), None)
        if not href:
            return
        path = unquote(urlparse(href).path).rstrip("/")
        name = PurePosixPath(path).name.strip()
        if name and name not in {".", ".."}:
            self.names.add(name)


def _json_folder_names(payload: object) -> set[str]:
    items = payload if isinstance(payload, list) else payload.get("value", []) if isinstance(payload, dict) else []
    names: set[str] = set()
    for item in items:
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            name = item.get("name", "")
        else:
            continue
        clean = str(name).strip().rstrip("/")
        if clean:
            names.add(PurePosixPath(unquote(clean)).name)
    return names


def submission_folder_names(location: str) -> set[str]:
    """Return immediate folder names from a local path or HTTP(S) listing."""
    clean = location.strip()
    if not clean:
        raise SubmissionSourceError("Configure Folder URL Path in Eval Parameters first")
    parsed = urlparse(clean)
    if parsed.scheme in {"", "file"}:
        path = Path(unquote(parsed.path) if parsed.scheme == "file" else clean).expanduser()
        if not path.is_dir():
            raise SubmissionSourceError("The configured submission folder was not found")
        try:
            return {item.name for item in path.iterdir() if item.is_dir()}
        except OSError as exc:
            raise SubmissionSourceError("The configured submission folder cannot be read") from exc
    if parsed.scheme not in {"http", "https"}:
        raise SubmissionSourceError("Folder URL Path must use HTTP, HTTPS, file, or a local path")
    try:
        request = Request(clean, headers={"Accept": "application/json, text/html"})
        with urlopen(request, timeout=10) as response:  # noqa: S310 - administrator-configured source
            content = response.read(_MAX_FOLDER_LISTING_BYTES + 1)
            content_type = response.headers.get_content_type()
    except Exception as exc:
        raise SubmissionSourceError("The configured Folder URL Path could not be reached") from exc
    if len(content) > _MAX_FOLDER_LISTING_BYTES:
        raise SubmissionSourceError("The configured folder listing is too large")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SubmissionSourceError("The configured folder listing is not UTF-8 text") from exc
    if content_type == "application/json" or text.lstrip().startswith(("[", "{")):
        try:
            return _json_folder_names(json.loads(text))
        except (json.JSONDecodeError, TypeError) as exc:
            raise SubmissionSourceError("The configured folder returned invalid JSON") from exc
    parser = _FolderLinkParser()
    parser.feed(text)
    return parser.names


def _safe_xml(content: bytes, label: str) -> ElementTree.Element:
    upper = content.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ContainerValidationError(f"The Excel {label} contains unsupported XML")
    try:
        return ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise ContainerValidationError(f"The Excel {label} is invalid") from exc


def _column_index(reference: str) -> int:
    match = _COLUMN_REFERENCE.match(reference or "")
    if not match:
        raise ContainerValidationError("The Excel sheet contains an invalid cell reference")
    number = 0
    for character in match.group(1):
        number = number * 26 + ord(character) - ord("A") + 1
    return number - 1


def _relationship_target(archive: zipfile.ZipFile) -> str:
    workbook = _safe_xml(archive.read("xl/workbook.xml"), "workbook")
    sheet = workbook.find("{*}sheets/{*}sheet")
    if sheet is None:
        raise ContainerValidationError("The Excel workbook does not contain a sheet")
    relationship_id = next(
        (
            value
            for key, value in sheet.attrib.items()
            if key == "id" or key.endswith("}id")
        ),
        None,
    )
    relationships = _safe_xml(
        archive.read("xl/_rels/workbook.xml.rels"), "relationships"
    )
    for relationship in relationships.findall("{*}Relationship"):
        if relationship.get("Id") != relationship_id:
            continue
        target = relationship.get("Target", "").replace("\\", "/")
        normalized = posixpath.normpath(
            target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
        )
        if (
            normalized.startswith("../")
            or PurePosixPath(normalized).is_absolute()
            or not normalized.startswith("xl/")
        ):
            break
        return normalized
    raise ContainerValidationError("The first Excel sheet could not be read")


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = _safe_xml(archive.read("xl/sharedStrings.xml"), "shared strings")
    except KeyError:
        return []
    return [
        "".join(text.text or "" for text in item.findall(".//{*}t"))
        for item in root.findall("{*}si")
    ]


def _number_formats(archive: zipfile.ZipFile) -> list[str | None]:
    """Return the custom number format assigned to each workbook cell style."""
    try:
        root = _safe_xml(archive.read("xl/styles.xml"), "styles")
    except KeyError:
        return []
    custom = {
        int(item.get("numFmtId", "-1")): item.get("formatCode", "")
        for item in root.findall("{*}numFmts/{*}numFmt")
    }
    cell_formats = root.find("{*}cellXfs")
    if cell_formats is None:
        return []
    return [custom.get(int(item.get("numFmtId", "0"))) for item in cell_formats]


def _display_number(raw: str, format_code: str | None) -> str:
    """Apply Excel identifier-style zero masks without converting IDs to floats."""
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return raw
    if number != number.to_integral_value():
        return raw
    plain_integer = str(int(number))
    if not format_code:
        return plain_integer

    code = format_code.split(";", 1)[0]
    tokens: list[str] = []
    placeholders = 0
    index = 0
    quoted = False
    while index < len(code):
        character = code[index]
        if character == '"':
            quoted = not quoted
        elif quoted:
            tokens.append(character)
        elif character == "0":
            tokens.append("\0")
            placeholders += 1
        elif character == "\\" and index + 1 < len(code):
            index += 1
            tokens.append(code[index])
        elif character in {"_", "*"} and index + 1 < len(code):
            index += 1
        elif character == "[":
            closing = code.find("]", index + 1)
            if closing < 0:
                return raw
            index = closing
        elif character in {"#", "?", ".", ",", "%", "@"} or character in {
            "E", "e", "D", "d", "M", "m", "Y", "y", "H", "h", "S", "s"
        }:
            return raw
        else:
            tokens.append(character)
        index += 1

    if quoted or not placeholders:
        return raw
    negative = number < 0
    digits = str(abs(int(number))).zfill(placeholders)
    overflow = digits[:-placeholders] if len(digits) > placeholders else ""
    formatted_digits = iter(digits[-placeholders:])
    displayed = overflow + "".join(
        next(formatted_digits) if token == "\0" else token for token in tokens
    )
    return f"-{displayed}" if negative else displayed


def _cell_text(
    cell: ElementTree.Element,
    shared: list[str],
    number_formats: list[str | None],
) -> str:
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        return "".join(text.text or "" for text in cell.findall(".//{*}t"))
    value = cell.find("{*}v")
    raw = "" if value is None or value.text is None else value.text
    if cell_type == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError) as exc:
            raise ContainerValidationError(
                "The Excel sheet contains an invalid shared string"
            ) from exc
    try:
        style_index = int(cell.get("s", "0"))
        format_code = number_formats[style_index]
    except (ValueError, IndexError):
        format_code = None
    return _display_number(raw, format_code)


def parse_candidate_workbook(content: bytes) -> list[dict[str, str]]:
    """Read the first worksheet and enforce the exact candidate roster schema."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ContainerValidationError("The uploaded file is not a valid .xlsx workbook") from exc

    with archive:
        members = archive.infolist()
        if len(members) > _MAX_ARCHIVE_FILES or sum(
            member.file_size for member in members
        ) > _MAX_UNCOMPRESSED_BYTES:
            raise ContainerValidationError("The Excel workbook is too large to process")
        try:
            worksheet_path = _relationship_target(archive)
            shared = _shared_strings(archive)
            number_formats = _number_formats(archive)
            worksheet = _safe_xml(archive.read(worksheet_path), "worksheet")
        except KeyError as exc:
            raise ContainerValidationError("The uploaded .xlsx workbook is incomplete") from exc

    sheet_rows: list[list[str]] = []
    for row in worksheet.findall(".//{*}sheetData/{*}row"):
        values: list[str] = []
        fallback_index = 0
        for cell in row.findall("{*}c"):
            index = _column_index(cell.get("r", "")) if cell.get("r") else fallback_index
            if index > 64:
                raise ContainerValidationError("The Excel sheet contains unexpected columns")
            while len(values) <= index:
                values.append("")
            values[index] = _cell_text(cell, shared, number_formats).strip()
            fallback_index = index + 1
        while values and not values[-1]:
            values.pop()
        if values:
            sheet_rows.append(values)

    if not sheet_rows:
        raise ContainerValidationError("The Excel file is empty")
    if tuple(sheet_rows[0]) != _HEADERS:
        raise ContainerValidationError(
            "Excel columns must be exactly: Name, Employee ID, Email, LOB"
        )

    candidates: list[dict[str, str]] = []
    for row_number, values in enumerate(sheet_rows[1:], start=2):
        if len(values) != len(_HEADERS) or any(not value for value in values):
            raise ContainerValidationError(
                f"Excel row {row_number} must contain Name, Employee ID, Email, and LOB"
            )
        for header, value, limit in zip(_HEADERS, values, _FIELD_LIMITS):
            if len(value) > limit:
                raise ContainerValidationError(
                    f"Excel row {row_number} {header} exceeds {limit} characters"
                )
        candidates.append(dict(zip(_FIELD_NAMES, values)))

    if not candidates:
        raise ContainerValidationError("The Excel file must contain at least one candidate")
    if len(candidates) > _MAX_ROWS:
        raise ContainerValidationError(
            f"The Excel file supports at most {_MAX_ROWS:,} candidates"
        )
    return candidates


def normalize_candidate_rows(rows: list[dict]) -> list[dict[str, str]]:
    """Validate roster rows received from the inline editor."""
    if not rows:
        raise ContainerValidationError("The candidate roster must contain at least one candidate")
    if len(rows) > _MAX_ROWS:
        raise ContainerValidationError(
            f"The candidate roster supports at most {_MAX_ROWS:,} candidates"
        )
    normalized: list[dict[str, str]] = []
    for row_number, row in enumerate(rows, start=1):
        values = [str(row.get(field, "")).strip() for field in _FIELD_NAMES]
        if any(not value for value in values):
            raise ContainerValidationError(
                f"Candidate row {row_number} must contain Name, Employee ID, Email, and LOB"
            )
        for header, value, limit in zip(_HEADERS, values, _FIELD_LIMITS):
            if len(value) > limit:
                raise ContainerValidationError(
                    f"Candidate row {row_number} {header} exceeds {limit} characters"
                )
        normalized.append(dict(zip(_FIELD_NAMES, values)))
    return normalized


def _build_workbook(rows: list[tuple], widths: tuple[int, ...], sheet_name: str) -> bytes:
    """Build a standards-compliant workbook with every value stored as text."""
    worksheet_rows: list[str] = []
    for row_number, row in enumerate(rows, start=1):
        cells = []
        for column_number, value in enumerate(row, start=1):
            number = column_number
            letters = ""
            while number:
                number, remainder = divmod(number - 1, 26)
                letters = chr(65 + remainder) + letters
            cells.append(
                f'<c r="{letters}{row_number}" t="inlineStr"><is><t xml:space="preserve">'
                f"{escape(str(value))}</t></is></c>"
            )
        worksheet_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<cols>'
            + "".join(
                f'<col min="{index}" max="{index}" width="{width}" customWidth="1"/>'
                for index, width in enumerate(widths, start=1)
            )
            + '</cols>'
            f'<sheetData>{"".join(worksheet_rows)}</sheetData></worksheet>',
        )
    return output.getvalue()


def build_candidate_workbook(candidates: list[dict[str, str]]) -> bytes:
    """Export the editable four-column source roster."""
    rows = [_HEADERS, *[tuple(candidate[field] for field in _FIELD_NAMES) for candidate in candidates]]
    return _build_workbook(rows, (24, 18, 32, 22), "Candidates")


def build_submission_workbook(candidates: list[dict[str, str]], check: dict) -> bytes:
    """Export the complete Submission Management table."""
    results = {
        result["email"].strip().casefold(): result for result in check["results"]
    }
    rows: list[tuple] = [(*_HEADERS, "Submitted", "Updated On")]
    for candidate in candidates:
        result = results.get(candidate["email"].strip().casefold())
        rows.append(
            (
                *(candidate[field] for field in _FIELD_NAMES),
                "Yes" if result and result["submitted"] else "No",
                result["updated_on"] if result else check["checked_at"],
            )
        )
    return _build_workbook(rows, (24, 18, 32, 22, 14, 25), "Submission Management")


_EVALUATION_EXPORT_COLUMNS = {
    "name": ("Name", 24),
    "employee_id": ("Employee ID", 18),
    "candidate_email": ("Email", 32),
    "lob": ("LOB", 20),
    "submitted": ("Submitted", 14),
    "evaluation_status": ("Evaluation Status", 22),
    "evaluation_date_time": ("Evaluation Date Time", 24),
    "comments": ("Comments", 48),
    "test_break": ("Test Break", 60),
    "report": ("Report", 60),
    "reeval": ("ReEval", 16),
    "email_content": ("Email", 60),
}


def build_evaluation_report_workbook(columns: list[str], rows: list[dict[str, str]]) -> bytes:
    """Export selected evaluation-table columns in the exact requested order."""
    if not columns:
        raise ContainerValidationError("Select at least one report column")
    if len(columns) != len(set(columns)):
        raise ContainerValidationError("Report columns cannot be duplicated")
    unknown = [column for column in columns if column not in _EVALUATION_EXPORT_COLUMNS]
    if unknown:
        raise ContainerValidationError("Unknown evaluation report column")
    if len(rows) > _MAX_ROWS:
        raise ContainerValidationError(
            f"The evaluation report supports at most {_MAX_ROWS:,} candidates"
        )
    headers = tuple(_EVALUATION_EXPORT_COLUMNS[column][0] for column in columns)
    widths = tuple(_EVALUATION_EXPORT_COLUMNS[column][1] for column in columns)
    workbook_rows: list[tuple] = [headers]
    total_characters = 0
    for row in rows:
        values = []
        for column in columns:
            value = str(row.get(column, ""))
            total_characters += len(value)
            # Excel limits a single cell to 32,767 characters.
            values.append(value[:32_767])
        workbook_rows.append(tuple(values))
    if total_characters > 20_000_000:
        raise ContainerValidationError("The requested evaluation report is too large")
    return _build_workbook(workbook_rows, widths, "Evaluation Report")


class CandidateRosterService:
    """Manage one normalized candidate roster for each root container."""

    def __init__(self, repository: ContainerRepository) -> None:
        self.repository = repository

    def _root(self, container_id: str) -> dict:
        container = self.repository.get(container_id)
        if container is None:
            raise ContainerNotFoundError(container_id)
        if container.get("parent_id") is not None:
            raise ContainerHierarchyError(
                "Candidate rosters belong to root containers only"
            )
        return container

    def get(self, container_id: str) -> dict:
        self._root(container_id)
        stored = self.repository.load_candidate_roster(container_id)
        return stored or {"filename": None, "uploaded_at": None, "candidates": []}

    def _child(self, parent_id: str, subcontainer_id: str) -> dict:
        self._root(parent_id)
        child = self.repository.get(subcontainer_id)
        if child is None:
            raise ContainerNotFoundError(subcontainer_id)
        if child.get("parent_id") != parent_id:
            raise ContainerHierarchyError(
                "The selected Subcontainer does not belong to this Container"
            )
        return child

    def replace(self, container_id: str, filename: str, content: bytes) -> dict:
        self._root(container_id)
        safe_name = safe_artifact_filename(filename)
        if not safe_name.lower().endswith(".xlsx"):
            raise ContainerValidationError("Candidate roster must be an .xlsx file")
        if not content:
            raise ContainerValidationError("Candidate roster must not be empty")
        candidates = parse_candidate_workbook(content)
        roster = {
            "filename": safe_name,
            "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "candidates": candidates,
        }
        return self.repository.replace_candidate_roster(container_id, roster)

    def replace_rows(self, container_id: str, rows: list[dict]) -> dict:
        self._root(container_id)
        current = self.repository.load_candidate_roster(container_id)
        if current is None:
            raise ContainerValidationError("Upload a candidate Excel file before editing")
        roster = {
            **current,
            "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "candidates": normalize_candidate_rows(rows),
        }
        return self.repository.replace_candidate_roster(container_id, roster)

    def download(self, container_id: str) -> bytes:
        roster = self.get(container_id)
        if not roster["candidates"]:
            raise ContainerValidationError("Upload a candidate Excel file before downloading")
        return build_candidate_workbook(roster["candidates"])

    def check_submissions(self, parent_id: str, subcontainer_id: str) -> dict:
        """Compare roster emails with immediate folders configured on a child container."""
        roster = self.get(parent_id)
        if not roster["candidates"]:
            raise ContainerValidationError("Upload a candidate Excel file before checking submissions")
        child = self._child(parent_id, subcontainer_id)
        location = str(child.get("settings", {}).get("folder_url_path", ""))
        folders = {name.strip().casefold() for name in submission_folder_names(location)}
        checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        previous = self.repository.load_submission_status(subcontainer_id) or {}
        previous_by_email = {
            str(result.get("email", "")).strip().casefold(): result
            for result in previous.get("results", [])
            if isinstance(result, dict)
        }
        results = []
        for candidate in roster["candidates"]:
            email_key = candidate["email"].strip().casefold()
            earlier = previous_by_email.get(email_key, {})
            already_submitted = earlier.get("submitted") is True
            submitted = already_submitted or email_key in folders
            results.append(
                {
                    "email": candidate["email"],
                    "submitted": submitted,
                    "updated_on": (
                        str(earlier.get("updated_on"))
                        if already_submitted and earlier.get("updated_on")
                        else checked_at
                    ),
                }
            )
        status = {
            "checked_at": checked_at,
            "results": results,
        }
        return self.repository.replace_submission_status(subcontainer_id, status)

    def get_submission_status(self, parent_id: str, subcontainer_id: str) -> dict:
        """Return the last saved comparison without re-reading the external folder."""
        self._child(parent_id, subcontainer_id)
        return self.repository.load_submission_status(subcontainer_id) or {
            "checked_at": None,
            "results": [],
        }

    def download_submissions(self, parent_id: str, subcontainer_id: str) -> bytes:
        """Export the six-column Submission Management view after a fresh check."""
        roster = self.get(parent_id)
        check = self.check_submissions(parent_id, subcontainer_id)
        return build_submission_workbook(roster["candidates"], check)
