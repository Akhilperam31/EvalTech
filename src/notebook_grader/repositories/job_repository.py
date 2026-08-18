"""Job persistence abstractions and single-process implementations."""

import json
import os
import re
import shutil
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from ..domain.models import JobRecord


class JobRepository(Protocol):
    def create(self, job_id: str, job: JobRecord) -> JobRecord: ...
    def get(self, job_id: str) -> JobRecord | None: ...
    def list(
        self,
        container_id: str | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[JobRecord]: ...
    def update(self, job_id: str, **changes: object) -> JobRecord: ...
    def delete_for_container(self, container_id: str) -> None: ...


class InMemoryJobRepository:
    """Thread-safe repository used by unit tests and explicit test injection."""

    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._lock = threading.RLock()

    def create(self, job_id: str, job: JobRecord) -> JobRecord:
        with self._lock:
            if job_id in self._jobs:
                raise ValueError(f"Job already exists: {job_id}")
            self._jobs[job_id] = deepcopy(job)
            return deepcopy(self._jobs[job_id])

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return deepcopy(job) if job is not None else None

    def list(
        self,
        container_id: str | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[JobRecord]:
        with self._lock:
            jobs = self._jobs.values()
            if container_id is not None:
                jobs = (job for job in jobs if job.get("container_id") == container_id)
            listings = [_job_listing(job) for job in jobs]
            listings.sort(
                key=lambda job: (job.get("created_at", ""), job.get("id", "")),
                reverse=True,
            )
            end = None if limit is None else offset + limit
            return deepcopy(listings[offset:end])

    def update(self, job_id: str, **changes: object) -> JobRecord:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(f"Unknown job: {job_id}")
            self._jobs[job_id].update(changes)  # type: ignore[typeddict-item]
            return deepcopy(self._jobs[job_id])

    def delete_for_container(self, container_id: str) -> None:
        with self._lock:
            self._jobs = {
                job_id: job
                for job_id, job in self._jobs.items()
                if job.get("container_id") != container_id
            }


_ID = re.compile(r"^[a-f0-9]{32}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json_default(value):
    scalar = getattr(value, "item", None)
    if callable(scalar):
        return scalar()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _job_listing(job: JobRecord) -> JobRecord:
    """Return lightweight job metadata for history and delete checks."""
    return {
        key: value
        for key, value in job.items()
        if key not in {"summary", "details"}
    }  # type: ignore[return-value]


class FileSystemJobRepository:
    """Persist reports as atomic JSON files for restart-safe job history.

    The lock coordinates threads in one API process. Multi-process deployments
    must replace this adapter with a shared transactional repository.
    """

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._index: dict[str, Path] = {}
        self._migrate_legacy_layout()
        self._index_existing_jobs()
        self._fail_interrupted_jobs()

    def _migrate_legacy_layout(self) -> None:
        """Move pre-container-nested job files into their owning container."""
        legacy_root = self.root / "_jobs"
        if not legacy_root.is_dir():
            return
        for legacy_container in legacy_root.iterdir():
            if not legacy_container.is_dir() or not _ID.fullmatch(
                legacy_container.name
            ):
                continue
            container_path = self.root / legacy_container.name
            if not container_path.is_dir():
                continue
            destination = container_path / "jobs"
            destination.mkdir(exist_ok=True)
            for path in legacy_container.glob("*.json"):
                target = destination / path.name
                if not target.exists():
                    os.replace(path, target)
            try:
                legacy_container.rmdir()
            except OSError:
                pass
        try:
            legacy_root.rmdir()
        except OSError:
            pass

    @staticmethod
    def _validate_id(value: str, label: str) -> str:
        if not _ID.fullmatch(value or ""):
            raise ValueError(f"Invalid {label} id")
        return value

    def _index_existing_jobs(self) -> None:
        for container_path in self.root.iterdir():
            if not container_path.is_dir() or not _ID.fullmatch(container_path.name):
                continue
            for path in (container_path / "jobs").glob("*.json"):
                if _ID.fullmatch(path.stem):
                    self._index[path.stem] = path
        legacy_root = self.root / "_jobs"
        if legacy_root.is_dir():
            for container_path in legacy_root.iterdir():
                if not container_path.is_dir() or not _ID.fullmatch(
                    container_path.name
                ):
                    continue
                for path in container_path.glob("*.json"):
                    if _ID.fullmatch(path.stem):
                        self._index.setdefault(path.stem, path)

    @staticmethod
    def _read(path: Path) -> JobRecord:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write(path: Path, job: JobRecord) -> None:
        temporary = path.with_name(f".{path.stem}-{uuid.uuid4().hex}.tmp")
        temporary.write_text(
            json.dumps(job, indent=2, sort_keys=True, default=_json_default),
            encoding="utf-8",
        )
        os.replace(temporary, path)

    def _fail_interrupted_jobs(self) -> None:
        for path in list(self._index.values()):
            try:
                job = self._read(path)
            except (OSError, json.JSONDecodeError):
                continue
            if job.get("status") != "running":
                continue
            job.update(
                status="failed",
                current=None,
                error="Grading service restarted before this job completed",
                updated_at=_utc_now(),
            )
            self._write(path, job)

    def create(self, job_id: str, job: JobRecord) -> JobRecord:
        container_id = str(job.get("container_id") or "")
        self._validate_id(job_id, "job")
        self._validate_id(container_id, "container")
        with self._lock:
            if job_id in self._index:
                raise ValueError(f"Job already exists: {job_id}")
            path = self.root / container_id / "jobs" / f"{job_id}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            stored = deepcopy(job)
            stored.setdefault("created_at", _utc_now())
            stored["updated_at"] = stored.get("updated_at") or stored["created_at"]
            self._write(path, stored)
            self._index[job_id] = path
            return deepcopy(stored)

    def get(self, job_id: str) -> JobRecord | None:
        if not _ID.fullmatch(job_id or ""):
            return None
        with self._lock:
            path = self._index.get(job_id)
            if path is None or not path.is_file():
                return None
            try:
                return deepcopy(self._read(path))
            except (OSError, json.JSONDecodeError):
                return None

    def list(
        self,
        container_id: str | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[JobRecord]:
        if container_id is not None and not _ID.fullmatch(container_id or ""):
            return []
        with self._lock:
            if container_id is None:
                paths = list(self._index.values())
            else:
                container_path = self.root / container_id / "jobs"
                legacy_path = self.root / "_jobs" / container_id
                paths = []
                if container_path.is_dir():
                    paths.extend(container_path.glob("*.json"))
                if legacy_path.is_dir():
                    paths.extend(legacy_path.glob("*.json"))
            jobs = []
            for path in paths:
                try:
                    jobs.append(_job_listing(self._read(path)))
                except (OSError, json.JSONDecodeError):
                    continue
            jobs.sort(
                key=lambda job: (job.get("created_at", ""), job.get("id", "")),
                reverse=True,
            )
            end = None if limit is None else offset + limit
            return deepcopy(jobs[offset:end])

    def update(self, job_id: str, **changes: object) -> JobRecord:
        with self._lock:
            path = self._index.get(job_id)
            if path is None or not path.is_file():
                raise KeyError(f"Unknown job: {job_id}")
            job = self._read(path)
            job.update(changes)  # type: ignore[typeddict-item]
            job["updated_at"] = _utc_now()
            self._write(path, job)
            return deepcopy(job)

    def delete_for_container(self, container_id: str) -> None:
        self._validate_id(container_id, "container")
        with self._lock:
            path = self.root / container_id / "jobs"
            deleted = None
            if path.is_dir():
                deleted = self.root / f".deleting-jobs-{container_id}-{uuid.uuid4().hex}"
                os.replace(path, deleted)
            for job_id, job_path in list(self._index.items()):
                if job_path.parent in {path, self.root / "_jobs" / container_id}:
                    self._index.pop(job_id, None)
            if deleted is not None:
                shutil.rmtree(deleted)
            legacy_path = self.root / "_jobs" / container_id
            if legacy_path.is_dir():
                shutil.rmtree(legacy_path)
