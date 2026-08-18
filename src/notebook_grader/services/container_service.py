"""Use cases for creating and managing logical grading containers."""

from __future__ import annotations

import json
import threading
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from ..config.settings import Settings
from ..domain.models import ContainerRecord
from ..repositories.container_repository import (
    ContainerIntegrityError,
    ContainerNotFoundError,
    ContainerRepository,
)
from .notebook_execution import is_supported_submission, validate_reference_document
from .rubric_service import load_rubric_from_bytes, rubric_public_summary


class ContainerValidationError(ValueError):
    pass


class ContainerNotConfiguredError(RuntimeError):
    pass


class ContainerHierarchyError(RuntimeError):
    pass


_RESERVED_DATASET_FILENAMES = {"submission.ipynb"}


def safe_artifact_filename(filename: str) -> str:
    original = filename or ""
    if (
        not original
        or original != original.strip()
        or Path(original).name != original
        or "/" in original
        or "\\" in original
        or original in {".", ".."}
    ):
        raise ContainerValidationError(
            "Artifact filename is empty or contains an unsafe path"
        )
    if len(original) > 160:
        raise ContainerValidationError("Artifact filename must be at most 160 characters")
    if any(ord(character) < 32 or ord(character) == 127 for character in original):
        raise ContainerValidationError("Artifact filename must not contain control characters")
    return original


def artifact_filename_key(filename: str) -> str:
    """Return a cross-platform comparison key without changing the stored name."""
    return unicodedata.normalize("NFC", filename).casefold()


def _artifact(filename: str, content: bytes) -> dict[str, str | int]:
    return {
        "filename": filename,
        "size": len(content),
        "sha256": sha256(content).hexdigest(),
    }


def is_container_configured(container: ContainerRecord) -> bool:
    """Infer state for records written before the explicit draft lifecycle."""
    configured = container.get("configured")
    if configured is not None:
        return bool(configured)
    return bool(
        container.get("reference_filename") and container.get("rubric_filename")
    )


def is_legacy_assessment(container: ContainerRecord) -> bool:
    """Identify configured roots that predate the parent/child hierarchy."""
    if container.get("parent_id") is not None:
        return False
    explicit = container.get("legacy_assessment")
    if explicit is not None:
        return bool(explicit)
    return "parent_id" not in container and is_container_configured(container)


def is_evaluation_target(container: ContainerRecord) -> bool:
    """Children and compatible pre-hierarchy roots own evaluation assets/jobs."""
    return container.get("parent_id") is not None or is_legacy_assessment(container)


class ContainerService:
    def __init__(self, repository: ContainerRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings
        self._operation_lock = threading.RLock()

    @contextmanager
    def operation(self) -> Iterator[None]:
        """Serialize hierarchy mutations, grading starts, and deletes in-process."""
        with self._operation_lock:
            yield

    def list(self) -> list[ContainerRecord]:
        records = self.repository.list()
        child_counts: dict[str, int] = {}
        for record in records:
            parent_id = record.get("parent_id")
            if parent_id is not None:
                child_counts[parent_id] = child_counts.get(parent_id, 0) + 1
        return [
            self._with_public_state(record, child_counts.get(record["id"], 0))
            for record in records
            if record.get("parent_id") is None
        ]

    def list_subcontainers(self, parent_id: str) -> list[ContainerRecord]:
        parent = self.repository.get(parent_id)
        if parent is None:
            raise ContainerNotFoundError(parent_id)
        if parent.get("parent_id") is not None:
            raise ContainerHierarchyError(
                "Sub-containers cannot contain other sub-containers"
            )
        return [
            self._with_public_state(record)
            for record in self.repository.list()
            if record.get("parent_id") == parent_id
        ]

    def get(self, container_id: str) -> ContainerRecord | None:
        record = self.repository.get(container_id)
        if record is None:
            return None
        subcontainer_count = None
        if record.get("parent_id") is None:
            subcontainer_count = sum(
                item.get("parent_id") == container_id
                for item in self.repository.list()
            )
        return self._with_public_state(record, subcontainer_count)

    @staticmethod
    def _with_configuration_state(record: ContainerRecord) -> ContainerRecord:
        record["configured"] = is_container_configured(record)
        if record["configured"]:
            record["revision"] = int(record.get("revision", 1))
        else:
            record["revision"] = 0
        return record

    @classmethod
    def _with_public_state(
        cls,
        record: ContainerRecord,
        subcontainer_count: int | None = None,
    ) -> ContainerRecord:
        record = cls._with_configuration_state(record)
        record["legacy_assessment"] = is_legacy_assessment(record)
        record["parent_id"] = record.get("parent_id")
        if record["parent_id"] is None:
            record["subcontainer_count"] = int(subcontainer_count or 0)
        else:
            record.pop("subcontainer_count", None)
        return record

    @staticmethod
    def _clean_identity(name: str, description: str) -> tuple[str, str]:
        clean_name = " ".join((name or "").split())
        clean_description = " ".join((description or "").split())
        if not 2 <= len(clean_name) <= 80:
            raise ContainerValidationError("Container name must be 2–80 characters")
        if len(clean_description) > 500:
            raise ContainerValidationError(
                "Container description must be at most 500 characters"
            )
        return clean_name, clean_description

    def create(
        self,
        *,
        name: str,
        description: str,
        reference: tuple[str, bytes] | None = None,
        rubric: tuple[str, bytes] | None = None,
        datasets: list[tuple[str, bytes]] | None = None,
        max_candidates: int | None = None,
        worker_count: int | None = None,
        folder_url_path: str | None = None,
    ) -> ContainerRecord:
        """Create a lightweight root used to organize evaluation sub-containers.

        Optional asset arguments retain compatibility for trusted service callers while
        the public endpoint deliberately exposes identity fields only.
        """
        clean_name, clean_description = self._clean_identity(name, description)
        has_legacy_configuration = any(
            value is not None
            for value in (
                reference,
                rubric,
                datasets,
                max_candidates,
                worker_count,
                folder_url_path,
            )
        )
        if has_legacy_configuration and (reference is None or rubric is None):
            raise ContainerValidationError(
                "Reference and rubric are both required for configuration"
            )
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record: ContainerRecord = {
            "id": self.repository.new_id(),
            "parent_id": None,
            "name": clean_name,
            "description": clean_description,
            "created_at": now,
            "updated_at": now,
            "configured": False,
            "is_default": False,
            "legacy_assessment": has_legacy_configuration,
            "datasets": [],
            "settings": {
                "kernel_name": "python3",
                "max_candidates": self.settings.max_candidates,
                "worker_count": self.settings.default_grade_workers,
                "folder_url_path": "",
            },
            "recent_jobs": [],
            "revision": 0,
        }
        draft = self.repository.create(record)
        if not has_legacy_configuration:
            return self._with_public_state(draft, 0)
        assert reference is not None and rubric is not None
        try:
            return self.configure(
                draft["id"],
                reference=reference,
                rubric=rubric,
                datasets=datasets or [],
                max_candidates=max_candidates,
                worker_count=worker_count,
                folder_url_path=folder_url_path,
            )
        except Exception:
            # Legacy one-call creation is transactional from the caller's perspective.
            try:
                self.repository.delete(draft["id"])
            except Exception:
                pass
            raise

    def create_subcontainer(
        self,
        parent_id: str,
        *,
        name: str,
        description: str,
    ) -> ContainerRecord:
        """Create an identity-only evaluation draft directly under a root."""
        clean_name, clean_description = self._clean_identity(name, description)
        with self.operation():
            parent = self.repository.get(parent_id)
            if parent is None:
                raise ContainerNotFoundError(parent_id)
            if parent.get("parent_id") is not None:
                raise ContainerHierarchyError(
                    "Sub-containers cannot contain other sub-containers"
                )
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            record: ContainerRecord = {
                "id": self.repository.new_id(),
                "parent_id": parent_id,
                "name": clean_name,
                "description": clean_description,
                "created_at": now,
                "updated_at": now,
                "configured": False,
                "is_default": False,
                "legacy_assessment": False,
                "datasets": [],
                "settings": {
                    "kernel_name": "python3",
                    "max_candidates": self.settings.max_candidates,
                    "worker_count": self.settings.default_grade_workers,
                    "folder_url_path": "",
                },
                "recent_jobs": [],
                "revision": 0,
            }
            return self._with_public_state(self.repository.create(record))

    def update_identity(
        self,
        container_id: str,
        *,
        name: str,
        description: str,
        is_default: bool | None = None,
    ) -> ContainerRecord:
        """Update container display fields without creating a grading revision."""
        clean_name, clean_description = self._clean_identity(name, description)
        with self.operation():
            current = self.repository.get(container_id)
            if current is None:
                raise ContainerNotFoundError(container_id)
            next_default = (
                bool(current.get("is_default", False))
                if is_default is None
                else bool(is_default)
            )
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            scope = current.get("parent_id")
            if next_default:
                for peer in self.repository.list():
                    if (
                        peer["id"] != container_id
                        and peer.get("parent_id") == scope
                        and peer.get("is_default") is True
                    ):
                        self.repository.update_identity(
                            peer["id"],
                            name=peer["name"],
                            description=peer.get("description", ""),
                            is_default=False,
                            updated_at=now,
                        )
            self.repository.update_identity(
                container_id,
                name=clean_name,
                description=clean_description,
                is_default=next_default,
                updated_at=now,
            )
            updated = self.get(container_id)
            if updated is None:  # Defensive: the operation lock keeps this unreachable.
                raise ContainerNotFoundError(container_id)
            return updated

    @staticmethod
    def _ensure_evaluation_target(container: ContainerRecord) -> None:
        if not is_evaluation_target(container):
            raise ContainerHierarchyError("Only sub-containers can be configured")

    def ensure_configuration_target(self, container_id: str) -> ContainerRecord:
        container = self.get(container_id)
        if container is None:
            raise ContainerNotFoundError(container_id)
        self._ensure_evaluation_target(container)
        return container

    def configure(
        self,
        container_id: str,
        *,
        reference: tuple[str, bytes] | None = None,
        references: list[tuple[str, bytes]] | None = None,
        rubric: tuple[str, bytes] | None = None,
        datasets: list[tuple[str, bytes]] | None = None,
        max_candidates: int | None = None,
        worker_count: int | None = None,
        folder_url_path: str | None = None,
        merge_references: bool = False,
    ) -> ContainerRecord:
        """Validate and atomically publish a configuration, reusing omitted assets."""
        stored_snapshot = self.repository.get(container_id)
        current_snapshot = self.get(container_id)
        if current_snapshot is None or stored_snapshot is None:
            raise ContainerNotFoundError(container_id)
        base_revision = int(stored_snapshot.get("revision", 0))
        if is_container_configured(current_snapshot) and (
            reference is None or rubric is None or datasets is None or merge_references
        ):
            existing_reference, existing_rubric, existing_datasets = self.repository.load_assets(container_id)
            existing_references = self.repository.load_references(container_id)
            if reference is None:
                references = list(existing_references.items())
                reference = existing_reference
            elif merge_references:
                uploaded_references = references or [reference]
                uploaded_keys = {
                    artifact_filename_key(safe_artifact_filename(name))
                    for name, _content in uploaded_references
                }
                references = [
                    *uploaded_references,
                    *(
                        (name, content)
                        for name, content in existing_references.items()
                        if artifact_filename_key(name) not in uploaded_keys
                    ),
                ]
            if rubric is None:
                rubric = existing_rubric
            if datasets is None:
                datasets = list(existing_datasets.items())
        elif reference is None and stored_snapshot.get("reference_filename"):
            retained_reference, retained_references, retained_datasets = (
                self.repository.load_retained_assets(container_id)
            )
            reference = retained_reference
            references = list(retained_references.items())
            if datasets is None:
                datasets = list(retained_datasets.items())
        if reference is None:
            raise ContainerValidationError("Choose at least one Hands On file")
        if rubric is None:
            raise ContainerValidationError("Create at least one rubric")
        datasets = datasets or []
        if len(datasets) > self.settings.max_datasets_per_container:
            raise ContainerValidationError(
                f"A container supports at most {self.settings.max_datasets_per_container} datasets"
            )

        reference_uploads = references or [reference]
        normalized_references: dict[str, bytes] = {}
        normalized_reference_keys: set[str] = set()
        for filename, content in reference_uploads:
            safe_name = safe_artifact_filename(filename)
            key = artifact_filename_key(safe_name)
            if key in normalized_reference_keys:
                raise ContainerValidationError(f"Duplicate Hands On filename: {safe_name}")
            if not is_supported_submission(safe_name):
                raise ContainerValidationError("Hands On files must be .ipynb or .py files")
            normalized_references[safe_name] = content
            normalized_reference_keys.add(key)
        reference_name = next(iter(normalized_references))
        rubric_name = safe_artifact_filename(rubric[0])
        if not rubric_name.lower().endswith((".yaml", ".yml")):
            raise ContainerValidationError("Rubric must be a .yaml or .yml file")

        all_artifacts = [*normalized_references.items(), rubric, *datasets]
        if (
            sum(len(content) for _filename, content in all_artifacts)
            > self.settings.max_container_bytes
        ):
            limit_mb = self.settings.max_container_bytes // (1024 * 1024)
            raise ContainerValidationError(
                f"Container artifacts exceed the combined {limit_mb} MB limit"
            )
        for filename, content in all_artifacts:
            if not content:
                raise ContainerValidationError(f"Artifact must not be empty: {filename}")
            if len(content) > self.settings.max_artifact_bytes:
                limit_mb = self.settings.max_artifact_bytes // (1024 * 1024)
                raise ContainerValidationError(
                    f"Artifact exceeds the {limit_mb} MB limit: {filename}"
                )

        for filename, content in normalized_references.items():
            try:
                validate_reference_document(content, filename)
            except ValueError as exc:
                raise ContainerValidationError(str(exc)) from exc

        normalized_datasets: dict[str, bytes] = {}
        normalized_dataset_keys: set[str] = set()
        for filename, content in datasets:
            safe_name = safe_artifact_filename(filename)
            key = artifact_filename_key(safe_name)
            if key in _RESERVED_DATASET_FILENAMES:
                raise ContainerValidationError(
                    f"Dataset filename is reserved by the grading runtime: {safe_name}"
                )
            if key in normalized_dataset_keys:
                raise ContainerValidationError(f"Duplicate dataset filename: {safe_name}")
            normalized_datasets[safe_name] = content
            normalized_dataset_keys.add(key)

        normalized_rubric = load_rubric_from_bytes(rubric[1])
        configured_rubrics = normalized_rubric.get("rubric_library") or [normalized_rubric]
        for configured_rubric in configured_rubrics:
            linked_name = str(configured_rubric.get("hands_on_file") or "").strip()
            if not linked_name:
                if len(configured_rubrics) > 1:
                    raise ContainerValidationError(
                        f'Rubric "{configured_rubric.get("name") or "Unnamed rubric"}" '
                        "must select a Hands On file"
                    )
                continue
            if not any(
                artifact_filename_key(name) == artifact_filename_key(linked_name)
                for name in normalized_references
            ):
                raise ContainerValidationError(
                    f'Hands On file "{linked_name}" selected by rubric '
                    f'"{configured_rubric.get("name") or "Unnamed rubric"}" is not uploaded'
                )
        requested_reference = str(normalized_rubric.get("hands_on_file") or "").strip()
        if requested_reference:
            selected_reference = next(
                (name for name in normalized_references if artifact_filename_key(name) == artifact_filename_key(requested_reference)),
                None,
            )
            if selected_reference is None:
                raise ContainerValidationError("The active rubric Hands On file is not included in this configuration")
            reference_name = selected_reference
        container_max_candidates = (
            self.settings.max_candidates if max_candidates is None else max_candidates
        )
        container_workers = (
            self.settings.default_grade_workers if worker_count is None else worker_count
        )
        if not 1 <= container_max_candidates <= self.settings.max_candidates:
            raise ContainerValidationError(
                f"Container candidate limit must be 1–{self.settings.max_candidates}"
            )
        if not 1 <= container_workers <= self.settings.max_grade_workers:
            raise ContainerValidationError(
                f"Container worker count must be 1–{self.settings.max_grade_workers}"
            )
        rubric_summary = rubric_public_summary(normalized_rubric)
        reference_metadata = _artifact(reference_name, normalized_references[reference_name])
        references_metadata = [
            _artifact(filename, normalized_references[filename])
            for filename in sorted(normalized_references)
        ]
        rubric_metadata = _artifact(rubric_name, rubric[1])
        dataset_metadata = [
            _artifact(filename, normalized_datasets[filename])
            for filename in sorted(normalized_datasets)
        ]
        with self.operation():
            current = self.repository.get(container_id)
            if current is None:
                raise ContainerNotFoundError(container_id)
            current = self._with_public_state(current)
            self._ensure_evaluation_target(current)
            current_folder_url_path = str(
                current.get("settings", {}).get("folder_url_path", "")
            ).strip()
            clean_folder_url_path = (
                current_folder_url_path
                if folder_url_path is None
                else folder_url_path.strip()
            )
            if len(clean_folder_url_path) > 2048:
                raise ContainerValidationError(
                    "Folder URL Path must be at most 2048 characters"
                )
            if any(
                ord(character) < 32 or ord(character) == 127
                for character in clean_folder_url_path
            ):
                raise ContainerValidationError(
                    "Folder URL Path must not contain control characters"
                )
            record: ContainerRecord = {
                **current,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "configured": True,
                "reference_filename": reference_name,
                "reference_filenames": sorted(normalized_references),
                "rubric_filename": rubric_name,
                "dataset_filenames": sorted(normalized_datasets),
                "reference": reference_metadata,
                "references": references_metadata,
                "rubric": {
                    **rubric_summary,
                    **rubric_metadata,
                    "summary": rubric_summary,
                },
                "datasets": dataset_metadata,
                "artifacts": {
                    "reference": reference_metadata,
                    "references": references_metadata,
                    "rubric": rubric_metadata,
                    "datasets": dataset_metadata,
                },
                "settings": {
                    "kernel_name": "python3",
                    "max_candidates": container_max_candidates,
                    "worker_count": container_workers,
                    "folder_url_path": clean_folder_url_path,
                },
                "revision": base_revision + 1,
            }
            record.pop("subcontainer_count", None)
            configured = self.repository.configure(
                record,
                (reference_name, normalized_references[reference_name]),
                (rubric_name, rubric[1]),
                normalized_datasets,
                normalized_references,
            )
            count = None
            if configured.get("parent_id") is None:
                count = sum(
                    item.get("parent_id") == container_id
                    for item in self.repository.list()
                )
            return self._with_public_state(configured, count)

    def load_assets(
        self, container_id: str
    ) -> tuple[tuple[str, bytes], dict, dict[str, bytes]]:
        container = self.get(container_id)
        if container is None:
            raise ContainerNotFoundError(container_id)
        self._ensure_evaluation_target(container)
        if not is_container_configured(container):
            raise ContainerNotConfiguredError("Container is not configured")
        reference, (_rubric_name, rubric_bytes), datasets = (
            self.repository.load_assets(container_id)
        )
        return reference, load_rubric_from_bytes(rubric_bytes), datasets

    def load_evaluation_matrix(
        self, container_id: str
    ) -> tuple[list[tuple[dict, tuple[str, bytes]]], dict[str, bytes]]:
        """Return every configured rubric paired with its Hands On reference."""
        container = self.get(container_id)
        if container is None:
            raise ContainerNotFoundError(container_id)
        self._ensure_evaluation_target(container)
        if not is_container_configured(container):
            raise ContainerNotConfiguredError("Container is not configured")
        primary, (_rubric_name, rubric_bytes), datasets = self.repository.load_assets(
            container_id
        )
        references = self.repository.load_references(container_id)
        root_rubric = load_rubric_from_bytes(rubric_bytes)
        rubrics = root_rubric.get("rubric_library") or [root_rubric]
        reference_by_key = {
            artifact_filename_key(name): (name, content)
            for name, content in references.items()
        }
        matrix: list[tuple[dict, tuple[str, bytes]]] = []
        for rubric in rubrics:
            requested = str(rubric.get("hands_on_file") or "").strip()
            if requested:
                reference = reference_by_key.get(artifact_filename_key(requested))
                if reference is None:
                    raise ContainerIntegrityError(
                        f'Hands On file for rubric "{rubric.get("name") or "Unnamed rubric"}" is missing'
                    )
            elif len(rubrics) == 1:
                reference = primary
            else:
                raise ContainerValidationError(
                    f'Rubric "{rubric.get("name") or "Unnamed rubric"}" must select a Hands On file'
                )
            matrix.append(({
                **rubric,
                "hands_on_file": requested or reference[0],
            }, reference))
        return matrix, datasets

    def delete_rubric(self, container_id: str, rubric_id: str) -> ContainerRecord:
        """Immediately persist rubric removal, retaining non-rubric configuration assets."""
        clean_id = str(rubric_id or "").strip()
        if not clean_id:
            raise ContainerValidationError("Rubric id is required")
        with self.operation():
            current = self.ensure_configuration_target(container_id)
            if not is_container_configured(current):
                raise ContainerValidationError("Container has no rubrics")
            _reference, (rubric_filename, rubric_bytes), _datasets = (
                self.repository.load_assets(container_id)
            )
            root = load_rubric_from_bytes(rubric_bytes)
            rubrics = root.get("rubric_library") or [root]
            if not any(str(item.get("id") or "") == clean_id for item in rubrics):
                raise ContainerValidationError("Rubric not found")
            remaining = [
                item for item in rubrics
                if str(item.get("id") or "") != clean_id
            ]
            if not remaining:
                self.repository.clear_rubric(
                    container_id,
                    updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                updated = self.get(container_id)
                if updated is None:
                    raise ContainerNotFoundError(container_id)
                return updated

            active_id = str(root.get("active_rubric_id") or "")
            active = next(
                (item for item in remaining if str(item.get("id") or "") == active_id),
                remaining[-1],
            )

            def definition(item: dict) -> dict:
                return {
                    key: value
                    for key, value in item.items()
                    if key not in {"active_rubric_id", "rubric_library"}
                }

            document = {
                **definition(active),
                "active_rubric_id": str(active.get("id") or ""),
                "rubric_library": [definition(item) for item in remaining],
            }
            settings = current.get("settings", {})
            return self.configure(
                container_id,
                rubric=(rubric_filename, json.dumps(document, indent=2).encode("utf-8")),
                max_candidates=int(settings.get("max_candidates", self.settings.max_candidates)),
                worker_count=int(settings.get("worker_count", self.settings.default_grade_workers)),
                folder_url_path=str(settings.get("folder_url_path", "")),
            )

    def delete_dataset(self, container_id: str, filename: str) -> ContainerRecord:
        """Publish a new immutable revision without one active dataset."""
        with self.operation():
            current = self.ensure_configuration_target(container_id)
            if not is_container_configured(current):
                raise ContainerValidationError("Container is not configured")
            reference, rubric, datasets = self.repository.load_assets(container_id)
            target_key = artifact_filename_key(safe_artifact_filename(filename))
            dataset_name = next(
                (name for name in datasets if artifact_filename_key(name) == target_key),
                None,
            )
            if dataset_name is None:
                raise ContainerValidationError("Dataset not found")
            rubric_payload = rubric
            remaining = [
                (name, content)
                for name, content in datasets.items()
                if name != dataset_name
            ]
            settings = current.get("settings", {})
            return self.configure(
                container_id,
                reference=reference,
                rubric=rubric_payload,
                datasets=remaining,
                max_candidates=int(settings.get("max_candidates", self.settings.max_candidates)),
                worker_count=int(settings.get("worker_count", self.settings.default_grade_workers)),
                folder_url_path=str(settings.get("folder_url_path", "")),
            )

    def delete_reference(self, container_id: str, filename: str) -> ContainerRecord:
        """Publish a new immutable revision without one Hands On file."""
        with self.operation():
            current = self.ensure_configuration_target(container_id)
            target_key = artifact_filename_key(safe_artifact_filename(filename))
            if not is_container_configured(current):
                reference_name = next(
                    (
                        name for name in current.get("reference_filenames", [])
                        if artifact_filename_key(name) == target_key
                    ),
                    None,
                )
                if reference_name is None:
                    raise ContainerValidationError("Hands On file not found")
                self.repository.remove_retained_reference(
                    container_id,
                    reference_name,
                    updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                updated = self.get(container_id)
                if updated is None:
                    raise ContainerNotFoundError(container_id)
                return updated
            primary_reference, rubric_payload, datasets = self.repository.load_assets(container_id)
            references = self.repository.load_references(container_id)
            reference_name = next(
                (name for name in references if artifact_filename_key(name) == target_key),
                None,
            )
            if reference_name is None:
                raise ContainerValidationError("Hands On file not found")
            if len(references) == 1:
                raise ContainerValidationError(
                    "At least one Hands On file is required. Upload another file before deleting this one"
                )

            rubric = load_rubric_from_bytes(rubric_payload[1])
            linked_rubrics = [rubric, *(rubric.get("rubric_library") or [])]
            linked = next(
                (
                    item.get("name") or "Unnamed rubric"
                    for item in linked_rubrics
                    if artifact_filename_key(str(item.get("hands_on_file") or "")) == target_key
                ),
                None,
            )
            if linked:
                raise ContainerValidationError(
                    f'Hands On file is used by rubric "{linked}". Update or delete that rubric first'
                )

            remaining = {
                name: content for name, content in references.items() if name != reference_name
            }
            next_primary_name = (
                primary_reference[0]
                if primary_reference[0] in remaining
                else next(iter(remaining))
            )
            settings = current.get("settings", {})
            return self.configure(
                container_id,
                reference=(next_primary_name, remaining[next_primary_name]),
                references=list(remaining.items()),
                rubric=rubric_payload,
                datasets=list(datasets.items()),
                max_candidates=int(settings.get("max_candidates", self.settings.max_candidates)),
                worker_count=int(settings.get("worker_count", self.settings.default_grade_workers)),
                folder_url_path=str(settings.get("folder_url_path", "")),
            )

    def add_datasets(
        self, container_id: str, uploads: list[tuple[str, bytes]]
    ) -> ContainerRecord:
        """Immediately publish uploaded datasets as a new immutable revision."""
        if not uploads:
            raise ContainerValidationError("Choose at least one dataset")
        with self.operation():
            current = self.ensure_configuration_target(container_id)
            if not is_container_configured(current):
                raise ContainerValidationError(
                    "Publish the reference and rubric before uploading datasets"
                )
            reference, rubric, datasets = self.repository.load_assets(container_id)
            combined = dict(datasets)
            combined_keys = {
                artifact_filename_key(name): name for name in combined
            }
            uploaded_keys: set[str] = set()
            for filename, content in uploads:
                safe_name = safe_artifact_filename(filename)
                key = artifact_filename_key(safe_name)
                if key in uploaded_keys:
                    raise ContainerValidationError(
                        f"Duplicate dataset filename: {safe_name}"
                    )
                uploaded_keys.add(key)
                previous_name = combined_keys.get(key)
                if previous_name is not None:
                    combined.pop(previous_name)
                combined[safe_name] = content
                combined_keys[key] = safe_name
            settings = current.get("settings", {})
            return self.configure(
                container_id,
                reference=reference,
                rubric=rubric,
                datasets=list(combined.items()),
                max_candidates=int(settings.get("max_candidates", self.settings.max_candidates)),
                worker_count=int(settings.get("worker_count", self.settings.default_grade_workers)),
                folder_url_path=str(settings.get("folder_url_path", "")),
            )

    def deletion_scope(self, container_id: str) -> list[str]:
        """Return a target and all descendants (children for valid hierarchies)."""
        records = self.repository.list()
        by_id = {record["id"]: record for record in records}
        if container_id not in by_id:
            raise ContainerNotFoundError(container_id)
        scope = [container_id]
        index = 0
        while index < len(scope):
            parent_id = scope[index]
            scope.extend(
                record["id"]
                for record in records
                if record.get("parent_id") == parent_id and record["id"] not in scope
            )
            index += 1
        return scope

    def delete(self, container_id: str) -> list[str]:
        with self.operation():
            scope = self.deletion_scope(container_id)
            self.repository.delete_many(list(reversed(scope)))
            return scope
