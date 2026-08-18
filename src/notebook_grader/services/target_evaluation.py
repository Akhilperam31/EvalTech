"""Resolve candidate notebooks from email-named target folders."""

from __future__ import annotations

import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse
from urllib.request import Request, urlopen

from ..config.settings import Settings
from .candidate_roster import SubmissionSourceError, submission_folder_names
from .container_service import ContainerValidationError, safe_artifact_filename


_MAX_LISTING_BYTES = 2 * 1024 * 1024


class _NotebookLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((value for key, value in attrs if key.lower() == "href"), None)
        if href and urlparse(href).path.lower().endswith(".ipynb"):
            self.links.append(href)


def _candidate_filename(email: str) -> str:
    try:
        return safe_artifact_filename(f"{email}.ipynb")
    except ContainerValidationError as exc:
        raise ContainerValidationError(f"Candidate email cannot be used as a report name: {email}") from exc


def _rubric_stems(rubrics: list[dict]) -> list[str]:
    """Return unambiguous Hands On stems used by multi-rubric matching."""
    if len(rubrics) <= 1:
        return []
    stems: list[str] = []
    seen: set[str] = set()
    for rubric in rubrics:
        hands_on_file = str(rubric.get("hands_on_file") or "").strip()
        if not hands_on_file:
            raise ContainerValidationError(
                f'Rubric "{rubric.get("name") or "Unnamed rubric"}" must select a Hands On file'
            )
        stem = Path(hands_on_file).stem.strip()
        key = stem.casefold()
        if not stem or key in seen:
            raise ContainerValidationError(
                "Each rubric must use a different Hands On filename for target evaluation"
            )
        seen.add(key)
        stems.append(stem)
    return stems


def _select_notebooks(email: str, names: list[str], rubrics: list[dict]) -> list[tuple[int, str]]:
    """Select one notebook, or one exact email/Hands-On match per rubric."""
    notebook_names = [name for name in names if Path(name).suffix.lower() == ".ipynb"]
    if len(rubrics) == 1:
        if len(notebook_names) == 1:
            return [(0, notebook_names[0])]
        hands_on_file = str(rubrics[0].get("hands_on_file") or "").strip()
        expected = f"{email}_{Path(hands_on_file).stem}.ipynb" if hands_on_file else ""
        matches = [
            name for name in notebook_names
            if expected and Path(name).name.casefold() == expected.casefold()
        ]
        if len(matches) == 1:
            unexpected = [name for name in notebook_names if name != matches[0]]
            raise ContainerValidationError(
                f"Candidate folder {email} contains notebook(s) not linked to the configured "
                f"rubric: {', '.join(unexpected)}. One rubric allows one candidate notebook; "
                "remove the unrelated notebook(s) or configure their rubrics"
            )
        if not notebook_names:
            raise ContainerValidationError(
                f"Candidate folder {email} does not contain an .ipynb file"
            )
        expected_detail = f' Expected filename: "{expected}".' if expected else ""
        raise ContainerValidationError(
            f"Candidate folder {email} contains {len(notebook_names)} notebooks but only one "
            f"rubric is configured.{expected_detail} Found: {', '.join(notebook_names)}"
        )

    by_name: dict[str, list[str]] = {}
    for name in notebook_names:
        by_name.setdefault(Path(name).name.casefold(), []).append(name)
    selected: list[tuple[int, str]] = []
    for index, stem in enumerate(_rubric_stems(rubrics)):
        expected = f"{email}_{stem}.ipynb"
        matches = by_name.get(expected.casefold(), [])
        if len(matches) != 1:
            raise ContainerValidationError(
                f'Candidate folder {email} must contain "{expected}" for rubric '
                f'"{rubrics[index].get("name") or "Unnamed rubric"}"'
            )
        selected.append((index, matches[0]))
    selected_keys = {Path(name).name.casefold() for _index, name in selected}
    unexpected = [
        name for name in notebook_names
        if Path(name).name.casefold() not in selected_keys
    ]
    if unexpected:
        raise ContainerValidationError(
            f"Candidate folder {email} contains notebook(s) with no configured rubric: "
            f"{', '.join(unexpected)}. Remove them or configure a rubric with a matching "
            "Hands On file"
        )
    return selected


def _matched_candidates(location: str, roster: list[dict]) -> list[tuple[str, str]]:
    folders = {name.strip().casefold(): name for name in submission_folder_names(location)}
    matches: list[tuple[str, str]] = []
    seen: set[str] = set()
    for candidate in roster:
        email = str(candidate.get("email") or "").strip()
        key = email.casefold()
        if key in folders and key not in seen:
            matches.append((email, folders[key]))
            seen.add(key)
    if not matches:
        raise ContainerValidationError("No candidate email folders from the roster were found at the target link")
    return matches


def _local_payloads(
    location: str,
    matches: list[tuple[str, str]],
    settings: Settings,
    rubrics: list[dict],
) -> list[dict]:
    parsed = urlparse(location.strip())
    root = Path(unquote(parsed.path) if parsed.scheme == "file" else location.strip()).expanduser().resolve()
    payloads: list[dict] = []
    total = 0
    folders = {item.name.casefold(): item for item in root.iterdir() if item.is_dir() and not item.is_symlink()}
    for email, folder_name in matches:
        folder = folders.get(folder_name.casefold())
        if folder is None:
            raise ContainerValidationError(f"Candidate folder cannot be a symbolic link: {email}")
        notebooks = sorted(
            item for item in folder.iterdir()
            if item.is_file() and not item.is_symlink() and item.suffix.lower() == ".ipynb"
        )
        for rubric_index, notebook_name in _select_notebooks(
            email, [item.name for item in notebooks], rubrics
        ):
            notebook = next(item for item in notebooks if item.name == notebook_name)
            size = notebook.stat().st_size
            if size > settings.max_artifact_bytes:
                raise ContainerValidationError(f"Candidate notebook exceeds the file limit: {email}")
            total += size
            if total > settings.max_job_bytes:
                raise ContainerValidationError("Candidate notebooks exceed the combined job size limit")
            payloads.append({
                "candidate": _candidate_filename(email),
                "source_name": notebook.name,
                "content": notebook.read_bytes(),
                "rubric_index": rubric_index,
            })
    return payloads


def _read_remote(url: str, limit: int, accept: str) -> tuple[bytes, str, str]:
    try:
        request = Request(url, headers={"Accept": accept})
        with urlopen(request, timeout=15) as response:  # noqa: S310 - user-selected evaluation source
            content = response.read(limit + 1)
            content_type = response.headers.get_content_type()
            final_url = response.geturl()
    except Exception as exc:
        raise SubmissionSourceError("The evaluation target could not be reached") from exc
    if len(content) > limit:
        raise ContainerValidationError("The evaluation target response exceeds the allowed size")
    return content, content_type, final_url


def _remote_notebook_links(folder_url: str, expected_origin: tuple[str, str]) -> list[tuple[str, str]]:
    content, content_type, final_url = _read_remote(
        folder_url, _MAX_LISTING_BYTES, "application/json, text/html"
    )
    parsed_final = urlparse(final_url)
    if (parsed_final.scheme, parsed_final.netloc) != expected_origin:
        raise SubmissionSourceError("The evaluation target redirected to a different server")
    names: list[str]
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SubmissionSourceError("The candidate folder listing is not UTF-8 text") from exc
    if content_type == "application/json" or text.lstrip().startswith(("[", "{")):
        try:
            payload = json.loads(text)
            items = payload if isinstance(payload, list) else payload.get("value", [])
            names = [str(item.get("name") if isinstance(item, dict) else item) for item in items]
            links = [name for name in names if name.lower().endswith(".ipynb")]
        except (json.JSONDecodeError, AttributeError, TypeError) as exc:
            raise SubmissionSourceError("The candidate folder returned invalid JSON") from exc
    else:
        parser = _NotebookLinkParser()
        parser.feed(text)
        links = parser.links
    resolved: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for link in links:
        notebook_url = urljoin(folder_url, link)
        parsed = urlparse(notebook_url)
        if (parsed.scheme, parsed.netloc) != expected_origin:
            raise SubmissionSourceError("Candidate notebook links must stay on the target server")
        name = Path(unquote(parsed.path)).name
        key = (name.casefold(), notebook_url)
        if name.lower().endswith(".ipynb") and key not in seen:
            resolved.append((name, notebook_url))
            seen.add(key)
    return resolved


def _remote_payloads(
    location: str,
    matches: list[tuple[str, str]],
    settings: Settings,
    rubrics: list[dict],
) -> list[dict]:
    base = location.rstrip("/") + "/"
    parsed_base = urlparse(base)
    origin = (parsed_base.scheme, parsed_base.netloc)
    payloads: list[dict] = []
    total = 0
    for email, folder_name in matches:
        folder_url = urljoin(base, f"{quote(folder_name, safe='@')}/")
        links = _remote_notebook_links(folder_url, origin)
        for rubric_index, notebook_name in _select_notebooks(
            email, [name for name, _url in links], rubrics
        ):
            notebook_url = next(
                url for name, url in links if name == notebook_name
            )
            content, _content_type, final_url = _read_remote(
                notebook_url,
                settings.max_artifact_bytes,
                "application/x-ipynb+json, application/json",
            )
            parsed_final = urlparse(final_url)
            if (parsed_final.scheme, parsed_final.netloc) != origin:
                raise SubmissionSourceError("The candidate notebook redirected to a different server")
            total += len(content)
            if total > settings.max_job_bytes:
                raise ContainerValidationError("Candidate notebooks exceed the combined job size limit")
            payloads.append({
                "candidate": _candidate_filename(email),
                "source_name": notebook_name,
                "content": content,
                "rubric_index": rubric_index,
            })
    return payloads


def candidate_notebooks_from_target(
    location: str,
    roster: list[dict],
    settings: Settings,
    rubrics: list[dict],
) -> list[dict]:
    """Load rubric-matched notebooks for roster emails with target folders."""
    clean = str(location or "").strip()
    if not clean:
        raise ContainerValidationError("Enter an evaluation target link")
    parsed = urlparse(clean)
    if parsed.scheme not in {"", "file", "http", "https"}:
        raise ContainerValidationError("Target link must use HTTP, HTTPS, file, or a local path")
    if not rubrics:
        raise ContainerValidationError("Create at least one rubric before target evaluation")
    _rubric_stems(rubrics)
    matches = _matched_candidates(clean, roster)
    if len(matches) > settings.max_candidates:
        raise ContainerValidationError(
            f"The target contains more than {settings.max_candidates} submitted candidates"
        )
    try:
        return (
            _local_payloads(clean, matches, settings, rubrics)
            if parsed.scheme in {"", "file"}
            else _remote_payloads(clean, matches, settings, rubrics)
        )
    except OSError as exc:
        raise SubmissionSourceError("The evaluation target cannot be read") from exc
