"""Persistent storage for logical grading containers and their artifacts."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from ..domain.models import ContainerRecord, JobRecord


_CONTAINER_ID = re.compile(r"^[a-f0-9]{32}$")


class ContainerNotFoundError(KeyError):
    pass


class ContainerIntegrityError(RuntimeError):
    pass


class ContainerConflictError(RuntimeError):
    """Raised when a stale configuration would overwrite a newer revision."""


class ContainerRepository(Protocol):
    def new_id(self) -> str: ...
    def list(self) -> list[ContainerRecord]: ...
    def get(self, container_id: str) -> ContainerRecord | None: ...
    def create(
        self,
        record: ContainerRecord,
        reference: tuple[str, bytes] | None = None,
        rubric: tuple[str, bytes] | None = None,
        datasets: dict[str, bytes] | None = None,
    ) -> ContainerRecord: ...
    def configure(
        self,
        record: ContainerRecord,
        reference: tuple[str, bytes],
        rubric: tuple[str, bytes],
        datasets: dict[str, bytes],
        references: dict[str, bytes] | None = None,
    ) -> ContainerRecord: ...
    def update_identity(
        self,
        container_id: str,
        *,
        name: str,
        description: str,
        is_default: bool,
        updated_at: str,
    ) -> ContainerRecord: ...
    def clear_rubric(self, container_id: str, *, updated_at: str) -> ContainerRecord: ...
    def remove_retained_reference(
        self, container_id: str, filename: str, *, updated_at: str
    ) -> ContainerRecord: ...
    def load_candidate_roster(self, container_id: str) -> dict | None: ...
    def replace_candidate_roster(self, container_id: str, roster: dict) -> dict: ...
    def load_submission_status(self, container_id: str) -> dict | None: ...
    def replace_submission_status(self, container_id: str, status: dict) -> dict: ...
    def load_assets(
        self, container_id: str
    ) -> tuple[tuple[str, bytes], tuple[str, bytes], dict[str, bytes]]: ...
    def load_references(self, container_id: str) -> dict[str, bytes]: ...
    def load_retained_assets(
        self, container_id: str
    ) -> tuple[tuple[str, bytes], dict[str, bytes], dict[str, bytes]]: ...
    def delete(self, container_id: str) -> None: ...
    def delete_many(self, container_ids: list[str]) -> None: ...
    def record_job(self, container_id: str, job: JobRecord) -> ContainerRecord: ...


class FileSystemContainerRepository:
    """Store each container in an isolated, atomically-created directory."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def _path(self, container_id: str) -> Path:
        if not _CONTAINER_ID.fullmatch(container_id or ""):
            raise ContainerNotFoundError(container_id)
        return self.root / container_id

    @staticmethod
    def _metadata_path(path: Path) -> Path:
        return path / "container.json"

    @staticmethod
    def _revision_path(path: Path, revision: int) -> Path:
        return path / "revisions" / f"{revision:06d}"

    def _read(self, path: Path) -> ContainerRecord:
        try:
            return json.loads(self._metadata_path(path).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            raise ContainerNotFoundError(path.name) from exc

    def _write(self, path: Path, record: ContainerRecord) -> None:
        destination = self._metadata_path(path)
        temporary = path / f".container-{uuid.uuid4().hex}.tmp"
        temporary.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, destination)

    @staticmethod
    def _verify_artifact(
        container_id: str,
        content: bytes,
        metadata: dict | None,
    ) -> None:
        if not metadata:
            return
        if "size" not in metadata and "sha256" not in metadata:
            return
        try:
            expected_size = int(metadata["size"])
            expected_sha256 = str(metadata["sha256"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ContainerIntegrityError(
                f"Container metadata is invalid: {container_id}"
            ) from exc
        if len(content) != expected_size or sha256(content).hexdigest() != expected_sha256:
            raise ContainerIntegrityError(
                f"Container artifact failed integrity validation: {container_id}"
            )

    def list(self) -> list[ContainerRecord]:
        with self._lock:
            records = []
            for path in self.root.iterdir():
                if not path.is_dir() or not _CONTAINER_ID.fullmatch(path.name):
                    continue
                try:
                    records.append(self._read(path))
                except ContainerNotFoundError:
                    continue
            records.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
            return deepcopy(records)

    def get(self, container_id: str) -> ContainerRecord | None:
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                return None
            return deepcopy(self._read(path))

    def create(
        self,
        record: ContainerRecord,
        reference: tuple[str, bytes] | None = None,
        rubric: tuple[str, bytes] | None = None,
        datasets: dict[str, bytes] | None = None,
    ) -> ContainerRecord:
        container_id = record["id"]
        destination = self._path(container_id)
        staging = self.root / f".creating-{container_id}-{uuid.uuid4().hex}"
        with self._lock:
            if destination.exists():
                raise ValueError(f"Container already exists: {container_id}")
            if (reference is None) != (rubric is None):
                raise ValueError("Reference and rubric must be stored together")
            try:
                staging.mkdir()
                if reference is not None and rubric is not None:
                    revision_path = self._revision_path(
                        staging, int(record.get("revision", 1))
                    )
                    (revision_path / "reference").mkdir(parents=True)
                    (revision_path / "rubric").mkdir()
                    (revision_path / "datasets").mkdir()
                    (revision_path / "reference" / reference[0]).write_bytes(
                        reference[1]
                    )
                    (revision_path / "rubric" / rubric[0]).write_bytes(rubric[1])
                    for filename, content in (datasets or {}).items():
                        (revision_path / "datasets" / filename).write_bytes(content)
                self._write(staging, record)
                os.replace(staging, destination)
            except Exception:
                shutil.rmtree(staging, ignore_errors=True)
                raise
            return deepcopy(record)

    def configure(
        self,
        record: ContainerRecord,
        reference: tuple[str, bytes],
        rubric: tuple[str, bytes],
        datasets: dict[str, bytes],
        references: dict[str, bytes] | None = None,
    ) -> ContainerRecord:
        """Commit one complete immutable asset revision and then publish its metadata."""
        container_id = record["id"]
        path = self._path(container_id)
        revision = int(record.get("revision", 0))
        staging = path / "revisions" / f".configuring-{revision:06d}-{uuid.uuid4().hex}"
        destination = self._revision_path(path, revision)
        with self._lock:
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            current = self._read(path)
            current_configured = current.get("configured")
            if current_configured is None:
                current_configured = bool(
                    current.get("reference_filename")
                    and current.get("rubric_filename")
                )
            current_revision = int(
                current.get("revision", 1 if current_configured else 0)
            )
            if revision != current_revision + 1:
                raise ContainerConflictError(
                    "Container configuration changed; reload it and try again"
                )
            if destination.exists():
                raise ContainerConflictError(
                    f"Container revision already exists: {revision}"
                )

            published = False
            try:
                (staging / "reference").mkdir(parents=True)
                (staging / "rubric").mkdir()
                (staging / "datasets").mkdir()
                for filename, content in (references or {reference[0]: reference[1]}).items():
                    (staging / "reference" / filename).write_bytes(content)
                (staging / "rubric" / rubric[0]).write_bytes(rubric[1])
                for filename, content in datasets.items():
                    (staging / "datasets" / filename).write_bytes(content)

                # The metadata is switched only after the full revision is present on disk.
                # A failed metadata write removes the unpublished revision, leaving the
                # previous record and its immutable assets intact.
                os.replace(staging, destination)
                published = True
                self._write(path, record)
            except Exception:
                shutil.rmtree(staging, ignore_errors=True)
                if published:
                    shutil.rmtree(destination, ignore_errors=True)
                raise
            return deepcopy(record)

    def update_identity(
        self,
        container_id: str,
        *,
        name: str,
        description: str,
        is_default: bool,
        updated_at: str,
    ) -> ContainerRecord:
        """Update display metadata without changing immutable grading revisions."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            record = self._read(path)
            record["name"] = name
            record["description"] = description
            record["is_default"] = bool(is_default)
            record["updated_at"] = updated_at
            self._write(path, record)
            return deepcopy(record)

    def clear_rubric(self, container_id: str, *, updated_at: str) -> ContainerRecord:
        """Persist a non-evaluable state while retaining reference and dataset assets."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            record = self._read(path)
            record["configured"] = False
            record["updated_at"] = updated_at
            record.pop("rubric_filename", None)
            record.pop("rubric", None)
            artifacts = dict(record.get("artifacts") or {})
            artifacts.pop("rubric", None)
            record["artifacts"] = artifacts
            self._write(path, record)
            return deepcopy(record)

    def remove_retained_reference(
        self, container_id: str, filename: str, *, updated_at: str
    ) -> ContainerRecord:
        """Remove one retained reference from an unconfigured container's metadata."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            record = self._read(path)
            names = [
                name for name in record.get("reference_filenames", [])
                if name != filename
            ]
            metadata = {
                item.get("filename"): item
                for item in record.get("references", [])
                if isinstance(item, dict) and item.get("filename")
            }
            remaining_metadata = [metadata[name] for name in names if name in metadata]
            artifacts = dict(record.get("artifacts") or {})
            if names:
                primary_name = (
                    record.get("reference_filename")
                    if record.get("reference_filename") in names
                    else names[0]
                )
                primary = metadata.get(primary_name)
                record["reference_filename"] = primary_name
                record["reference_filenames"] = names
                record["references"] = remaining_metadata
                if primary is not None:
                    record["reference"] = primary
                    artifacts["reference"] = primary
                artifacts["references"] = remaining_metadata
            else:
                for key in ("reference_filename", "reference_filenames", "reference", "references"):
                    record.pop(key, None)
                artifacts.pop("reference", None)
                artifacts.pop("references", None)
            record["artifacts"] = artifacts
            record["updated_at"] = updated_at
            self._write(path, record)
            return deepcopy(record)

    def load_candidate_roster(self, container_id: str) -> dict | None:
        """Load the uploaded candidate roster attached to a root container."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            roster_path = path / "candidate-roster.json"
            if not roster_path.is_file():
                return None
            try:
                payload = json.loads(roster_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ContainerIntegrityError(
                    f"Candidate roster metadata is invalid: {container_id}"
                ) from exc
            if not isinstance(payload, dict) or not isinstance(
                payload.get("candidates"), list
            ):
                raise ContainerIntegrityError(
                    f"Candidate roster metadata is invalid: {container_id}"
                )
            return deepcopy(payload)

    def replace_candidate_roster(self, container_id: str, roster: dict) -> dict:
        """Atomically replace one root container's normalized candidate roster."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            destination = path / "candidate-roster.json"
            temporary = path / f".candidate-roster-{uuid.uuid4().hex}.tmp"
            try:
                temporary.write_text(
                    json.dumps(roster, indent=2, sort_keys=True), encoding="utf-8"
                )
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
            return deepcopy(roster)

    def load_submission_status(self, container_id: str) -> dict | None:
        """Load the latest persisted submission-folder comparison for a child."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            status_path = path / "submission-status.json"
            if not status_path.is_file():
                return None
            try:
                payload = json.loads(status_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ContainerIntegrityError(
                    f"Submission status metadata is invalid: {container_id}"
                ) from exc
            if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
                raise ContainerIntegrityError(
                    f"Submission status metadata is invalid: {container_id}"
                )
            return deepcopy(payload)

    def replace_submission_status(self, container_id: str, status: dict) -> dict:
        """Atomically persist the latest submission-folder comparison."""
        with self._lock:
            path = self._path(container_id)
            if not path.is_dir():
                raise ContainerNotFoundError(container_id)
            destination = path / "submission-status.json"
            temporary = path / f".submission-status-{uuid.uuid4().hex}.tmp"
            try:
                temporary.write_text(
                    json.dumps(status, indent=2, sort_keys=True), encoding="utf-8"
                )
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
            return deepcopy(status)

    def load_assets(
        self, container_id: str
    ) -> tuple[tuple[str, bytes], tuple[str, bytes], dict[str, bytes]]:
        with self._lock:
            path = self._path(container_id)
            record = self._read(path)
            revision_path = self._revision_path(path, int(record.get("revision", 1)))
            # Compatibility for containers created before revision directories.
            assets_path = revision_path if revision_path.is_dir() else path
            reference_name = record["reference_filename"]
            rubric_name = record["rubric_filename"]
            try:
                reference = (
                    reference_name,
                    (assets_path / "reference" / reference_name).read_bytes(),
                )
                rubric = (
                    rubric_name,
                    (assets_path / "rubric" / rubric_name).read_bytes(),
                )
                datasets = {
                    name: (assets_path / "datasets" / name).read_bytes()
                    for name in record.get("dataset_filenames", [])
                }
            except FileNotFoundError as exc:
                raise ContainerNotFoundError(container_id) from exc
            artifact_metadata = record.get("artifacts", {})
            self._verify_artifact(
                container_id,
                reference[1],
                record.get("reference") or artifact_metadata.get("reference"),
            )
            self._verify_artifact(
                container_id,
                rubric[1],
                artifact_metadata.get("rubric") or record.get("rubric"),
            )
            dataset_metadata = {
                item.get("filename"): item
                for item in record.get("datasets", [])
                if isinstance(item, dict) and item.get("filename")
            }
            for name, content in datasets.items():
                self._verify_artifact(container_id, content, dataset_metadata.get(name))
            return reference, rubric, datasets

    def load_references(self, container_id: str) -> dict[str, bytes]:
        """Load every Hands On file in the active immutable revision."""
        with self._lock:
            path = self._path(container_id)
            record = self._read(path)
            revision_path = self._revision_path(path, int(record.get("revision", 1)))
            assets_path = revision_path if revision_path.is_dir() else path
            names = record.get("reference_filenames") or [record["reference_filename"]]
            try:
                return {
                    name: (assets_path / "reference" / name).read_bytes()
                    for name in names
                }
            except FileNotFoundError as exc:
                raise ContainerNotFoundError(container_id) from exc

    def load_retained_assets(
        self, container_id: str
    ) -> tuple[tuple[str, bytes], dict[str, bytes], dict[str, bytes]]:
        """Load references/datasets retained after the final rubric is deleted."""
        with self._lock:
            path = self._path(container_id)
            record = self._read(path)
            revision_path = self._revision_path(path, int(record.get("revision", 1)))
            assets_path = revision_path if revision_path.is_dir() else path
            reference_name = record["reference_filename"]
            reference_names = record.get("reference_filenames") or [reference_name]
            try:
                references = {
                    name: (assets_path / "reference" / name).read_bytes()
                    for name in reference_names
                }
                datasets = {
                    name: (assets_path / "datasets" / name).read_bytes()
                    for name in record.get("dataset_filenames", [])
                }
            except FileNotFoundError as exc:
                raise ContainerNotFoundError(container_id) from exc
            return (reference_name, references[reference_name]), references, datasets

    def delete(self, container_id: str) -> None:
        self.delete_many([container_id])

    def delete_many(self, container_ids: list[str]) -> None:
        """Atomically hide a validated set of containers before removing it.

        Renaming every target while holding the repository lock prevents callers
        from observing a root after only some of its children have been removed.
        A rename failure restores every target that was already staged.
        """
        with self._lock:
            ordered_ids = list(dict.fromkeys(container_ids))
            targets = [
                (container_id, self._path(container_id))
                for container_id in ordered_ids
            ]
            for container_id, path in targets:
                if not path.is_dir():
                    raise ContainerNotFoundError(container_id)

            staged: list[tuple[Path, Path]] = []
            try:
                for container_id, path in targets:
                    deleted = self.root / f".deleting-{container_id}-{uuid.uuid4().hex}"
                    os.replace(path, deleted)
                    staged.append((path, deleted))
            except Exception:
                for original, deleted in reversed(staged):
                    if deleted.exists() and not original.exists():
                        os.replace(deleted, original)
                raise

            for _original, deleted in staged:
                shutil.rmtree(deleted)

    def record_job(self, container_id: str, job: JobRecord) -> ContainerRecord:
        with self._lock:
            path = self._path(container_id)
            record = self._read(path)
            if job.get("container_id") != container_id:
                raise ValueError("Cannot record a job under a different container")
            passed = sum(
                row.get("Final Verdict") == "Passed" for row in job.get("summary", [])
            )
            history_item = {
                "id": job.get("id"),
                "status": job.get("status"),
                "report_date": job.get("report_date"),
                "total": job.get("total", 0),
                "passed": passed,
                "failed": max(0, int(job.get("total", 0)) - passed),
                "error": job.get("error", ""),
                "container_revision": job.get("container_revision", 1),
            }
            history = [
                item for item in record.get("recent_jobs", []) if item.get("id") != job.get("id")
            ]
            record["recent_jobs"] = [history_item, *history][:20]
            record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._write(path, record)
            return deepcopy(record)
