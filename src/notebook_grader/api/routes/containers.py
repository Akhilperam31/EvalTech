"""Logical grading-container endpoints."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from ...config.settings import Settings
from ...repositories.container_repository import (
    ContainerConflictError,
    ContainerNotFoundError,
)
from ...repositories.job_repository import JobRepository
from ...services.container_service import (
    ContainerHierarchyError,
    ContainerService,
    ContainerValidationError,
)
from ...services.rubric_service import RubricError
from ..dependencies import get_container_service, get_job_repository, get_settings
from ..uploads import UploadLimitError, read_uploads


router = APIRouter(prefix="/containers", tags=["containers"])


@router.get("")
def list_containers(service: ContainerService = Depends(get_container_service)):
    return service.list()


@router.post("", status_code=201)
async def create_container(
    name: str = Form(...),
    description: str = Form(""),
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.create(
            name=name,
            description=description,
        )
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{parent_id}/subcontainers")
def list_subcontainers(
    parent_id: str,
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.list_subcontainers(parent_id)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{parent_id}/subcontainers", status_code=201)
async def create_subcontainer(
    parent_id: str,
    name: str = Form(...),
    description: str = Form(""),
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.create_subcontainer(
            parent_id,
            name=name,
            description=description,
        )
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{container_id}/configuration")
async def configure_container(
    container_id: str,
    reference: list[UploadFile] | None = File(None),
    rubric: UploadFile | None = File(None),
    datasets: list[UploadFile] | None = File(None),
    max_candidates: int | None = Form(None),
    worker_count: int | None = Form(None),
    folder_url_path: str | None = Form(None),
    service: ContainerService = Depends(get_container_service),
    settings: Settings = Depends(get_settings),
):
    try:
        service.ensure_configuration_target(container_id)
        if len(datasets or []) > settings.max_datasets_per_container:
            raise ContainerValidationError(
                "A container supports at most "
                f"{settings.max_datasets_per_container} datasets"
            )
        payloads = await read_uploads(
            [*(reference or []), *([rubric] if rubric else []), *(datasets or [])],
            per_file_limit=settings.max_artifact_bytes,
            total_limit=settings.max_container_bytes,
            label="Artifact",
        )
        reference_count = len(reference or [])
        reference_payloads = payloads[:reference_count]
        rubric_payload = payloads[reference_count] if rubric else None
        dataset_payloads = payloads[reference_count + (1 if rubric else 0):] if datasets is not None else None
        return service.configure(
            container_id,
            reference=reference_payloads[0] if reference_payloads else None,
            references=reference_payloads or None,
            rubric=rubric_payload,
            datasets=dataset_payloads,
            max_candidates=max_candidates,
            worker_count=worker_count,
            folder_url_path=folder_url_path,
            merge_references=True,
        )
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ContainerValidationError, RubricError, UploadLimitError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{container_id}/datasets/{filename}")
def delete_container_dataset(
    container_id: str,
    filename: str,
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.delete_dataset(container_id, filename)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ContainerValidationError, RubricError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{container_id}/references/{filename}")
def delete_container_reference(
    container_id: str,
    filename: str,
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.delete_reference(container_id, filename)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ContainerValidationError, RubricError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{container_id}/rubrics/{rubric_id}")
def delete_container_rubric(
    container_id: str,
    rubric_id: str,
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.delete_rubric(container_id, rubric_id)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ContainerValidationError, RubricError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{container_id}/datasets")
async def upload_container_datasets(
    container_id: str,
    datasets: list[UploadFile] = File(...),
    service: ContainerService = Depends(get_container_service),
    settings: Settings = Depends(get_settings),
):
    try:
        if len(datasets) > settings.max_datasets_per_container:
            raise ContainerValidationError(
                f"A container supports at most {settings.max_datasets_per_container} datasets"
            )
        payloads = await read_uploads(
            datasets,
            per_file_limit=settings.max_artifact_bytes,
            total_limit=settings.max_container_bytes,
            label="Dataset",
        )
        return service.add_datasets(container_id, payloads)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerHierarchyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ContainerValidationError, RubricError, UploadLimitError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{container_id}")
def get_container(
    container_id: str,
    service: ContainerService = Depends(get_container_service),
):
    try:
        container = service.get(container_id)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    if container is None:
        raise HTTPException(status_code=404, detail="Container not found")
    return container


@router.put("/{container_id}")
def update_container_identity(
    container_id: str,
    name: str = Form(...),
    description: str = Form(""),
    is_default: bool | None = Form(None),
    service: ContainerService = Depends(get_container_service),
):
    try:
        return service.update_identity(
            container_id,
            name=name,
            description=description,
            is_default=is_default,
        )
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{container_id}", status_code=204)
def delete_container(
    container_id: str,
    service: ContainerService = Depends(get_container_service),
    jobs: JobRepository = Depends(get_job_repository),
):
    with service.operation():
        try:
            scope = service.deletion_scope(container_id)
        except ContainerNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Container not found") from exc
        if any(
            job.get("status") == "running"
            for target_id in scope
            for job in jobs.list(target_id)
        ):
            raise HTTPException(
                status_code=409,
                detail="Cannot delete a container with a running job",
            )
        try:
            deleted_ids = service.delete(container_id)
        except ContainerNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Container not found") from exc
        delete_jobs = getattr(jobs, "delete_for_container", None)
        if delete_jobs is not None:
            for deleted_id in deleted_ids:
                delete_jobs(deleted_id)
    return Response(status_code=204)
