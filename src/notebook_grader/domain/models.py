"""Typed domain contracts without framework dependencies."""

from typing import Any, Literal, TypedDict


JobStatus = Literal["running", "complete", "failed"]


class ArtifactRecord(TypedDict):
    filename: str
    size: int
    sha256: str


class ContainerSettings(TypedDict):
    kernel_name: str
    max_candidates: int
    worker_count: int
    folder_url_path: str


class JobRecord(TypedDict, total=False):
    id: str
    status: JobStatus
    total: int
    completed: int
    current: str | None
    summary: list[dict[str, Any]]
    details: list[dict[str, Any]]
    rubric: dict[str, Any]
    rubric_filename: str
    workers: int
    report_date: str
    report_stamp: str
    error: str
    container_id: str
    container_revision: int
    created_at: str
    updated_at: str


class ContainerRecord(TypedDict, total=False):
    id: str
    parent_id: str | None
    name: str
    description: str
    configured: bool
    legacy_assessment: bool
    subcontainer_count: int
    created_at: str
    updated_at: str
    reference_filename: str
    rubric_filename: str
    dataset_filenames: list[str]
    rubric: dict[str, Any]
    recent_jobs: list[dict[str, Any]]
    revision: int
    reference: ArtifactRecord
    datasets: list[ArtifactRecord]
    artifacts: dict[str, Any]
    settings: ContainerSettings
