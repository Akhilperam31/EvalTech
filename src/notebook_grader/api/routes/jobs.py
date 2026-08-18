"""Container-scoped grading job endpoints."""

import uuid
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
)

from ...config.settings import Settings
from ...repositories.container_repository import (
    ContainerIntegrityError,
    ContainerNotFoundError,
)
from ...repositories.job_repository import JobRepository
from ...services.container_service import (
    ContainerNotConfiguredError,
    ContainerService,
    ContainerValidationError,
    artifact_filename_key,
    is_container_configured,
    is_evaluation_target,
    safe_artifact_filename,
)
from ...services.notebook_execution import (
    is_supported_submission,
    validate_submission_document,
)
from ...services.rubric_service import rubric_public_summary
from ...workers.grading_worker import GradingWorker
from ..dependencies import (
    get_container_service,
    get_grading_worker,
    get_job_repository,
    get_settings,
)
from ..uploads import UploadLimitError, read_uploads


router = APIRouter(prefix="/containers/{container_id}", tags=["grading"])


@router.post("/grade", status_code=202)
async def create_job(
    container_id: str,
    background_tasks: BackgroundTasks,
    candidates: list[UploadFile] = File(...),
    container_service: ContainerService = Depends(get_container_service),
    repository: JobRepository = Depends(get_job_repository),
    worker: GradingWorker = Depends(get_grading_worker),
    settings: Settings = Depends(get_settings),
):
    try:
        container = container_service.get(container_id)
        if container is None:
            raise ContainerNotFoundError(container_id)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    if not is_evaluation_target(container):
        raise HTTPException(
            status_code=409,
            detail="Only sub-containers can be evaluated",
        )
    if not is_container_configured(container):
        raise HTTPException(status_code=409, detail="Container is not configured")

    if not candidates:
        raise HTTPException(status_code=400, detail="At least one candidate is required")
    candidate_limit = int(
        container.get("settings", {}).get("max_candidates", settings.max_candidates)
    )
    if len(candidates) > candidate_limit:
        raise HTTPException(
            status_code=400,
            detail=f"A maximum of {candidate_limit} candidates is allowed per job",
        )
    try:
        candidate_names = [safe_artifact_filename(item.filename or "") for item in candidates]
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if any(not is_supported_submission(name) for name in candidate_names):
        raise HTTPException(status_code=400, detail="Candidates must be .ipynb or .py files")
    if len({artifact_filename_key(name) for name in candidate_names}) != len(
        candidate_names
    ):
        raise HTTPException(status_code=400, detail="Candidate filenames must be unique")

    try:
        uploaded_payloads = await read_uploads(
            candidates,
            per_file_limit=settings.max_artifact_bytes,
            total_limit=settings.max_job_bytes,
            label="Candidate",
        )
    except UploadLimitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    candidate_payloads = [
        (safe_name, content)
        for safe_name, (_uploaded_name, content) in zip(candidate_names, uploaded_payloads)
    ]
    if any(not content for _name, content in candidate_payloads):
        raise HTTPException(status_code=400, detail="Candidate files must not be empty")
    try:
        for filename, content in candidate_payloads:
            validate_submission_document(content, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with container_service.operation():
        try:
            container = container_service.get(container_id)
            if container is None:
                raise ContainerNotFoundError(container_id)
            reference, rubric, assignment_data = container_service.load_assets(container_id)
        except ContainerNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Container not found") from exc
        except ContainerNotConfiguredError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ContainerIntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="Container artifacts failed integrity validation",
            ) from exc

        job_id = uuid.uuid4().hex
        created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        job = repository.create(
            job_id,
            {
                "id": job_id,
                "container_id": container_id,
                "container_revision": int(container.get("revision", 1)),
                "status": "running",
                "total": len(candidate_payloads),
                "completed": 0,
                "current": None,
                "summary": [],
                "details": [],
                "rubric": rubric_public_summary(rubric),
                "rubric_filename": container["rubric_filename"],
                "created_at": created_at,
                "updated_at": created_at,
            },
        )
    background_tasks.add_task(
        worker.run,
        job_id,
        reference[0],
        reference[1],
        candidate_payloads,
        rubric,
        assignment_data,
        container_id,
        int(
            container.get("settings", {}).get(
                "worker_count", settings.default_grade_workers
            )
        ),
    )
    return job


@router.get("/jobs")
def list_jobs(
    container_id: str,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    repository: JobRepository = Depends(get_job_repository),
    container_service: ContainerService = Depends(get_container_service),
):
    try:
        if container_service.get(container_id) is None:
            raise ContainerNotFoundError(container_id)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    return repository.list(container_id, limit=limit, offset=offset)


@router.get("/jobs/{job_id}")
def get_job(
    container_id: str,
    job_id: str,
    repository: JobRepository = Depends(get_job_repository),
    container_service: ContainerService = Depends(get_container_service),
):
    try:
        if container_service.get(container_id) is None:
            raise ContainerNotFoundError(container_id)
    except ContainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Container not found") from exc
    job = repository.get(job_id)
    if job is None or job.get("container_id") != container_id:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
