"""Container-scoped grading job endpoints."""

import uuid
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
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
from ...services.candidate_roster import CandidateRosterService, SubmissionSourceError
from ...services.notebook_execution import (
    is_supported_submission,
    validate_submission_document,
)
from ...services.rubric_service import rubric_public_summary
from ...services.reporting import summarize
from ...services.target_evaluation import candidate_notebooks_from_target
from ...workers.grading_worker import GradingWorker
from ..dependencies import (
    get_container_service,
    get_container_repository,
    get_grading_worker,
    get_job_repository,
    get_settings,
)
from ..uploads import UploadLimitError, read_uploads


router = APIRouter(prefix="/containers/{container_id}", tags=["grading"])


def _candidate_key(name: object) -> str:
    value = str(name or "").strip().casefold()
    for suffix in (".ipynb", ".py"):
        if value.endswith(suffix):
            return value[: -len(suffix)]
    return value


def _container_signature(container_service: ContainerService, container_id: str) -> str:
    container = container_service.get(container_id)
    if container is None:
        return "Grading Team"
    parent_id = container.get("parent_id")
    if parent_id:
        parent = container_service.get(str(parent_id))
        if parent and str(parent.get("name") or "").strip():
            return str(parent["name"]).strip()
    return str(container.get("name") or "Grading Team").strip() or "Grading Team"


def _refresh_email_copy(report: dict, signature_name: str) -> None:
    body = str(report.get("Email Body") or "")
    if not body:
        return
    old_instruction = (
        "Please fix these cells using the reference above, re-run all notebook cells, "
        "and resubmit."
    )
    new_instruction = (
        "Please fix the identified cells based on the reference solution provided above "
        "and re-run all cells in the notebook.\n\n"
        "**Note:** There is no need to resubmit the notebook, as the submission has "
        "already been evaluated."
    )
    body = body.replace(old_instruction, new_instruction)
    body = body.replace(
        "Regards,\nGrading Team",
        f"Regards,\n**{signature_name}**\nAI & GenAI Talent Transformation\nCTO & Ecosystem",
    )
    body = body.replace(
        "Regards,\n**Grading Team**\nAI & GenAI Talent Transformation\nCTO & Ecosystem",
        f"Regards,\n**{signature_name}**\nAI & GenAI Talent Transformation\nCTO & Ecosystem",
    )
    report["Email Body"] = body


def _test_breakdown(rows: list[dict]) -> list[dict]:
    return [
        {
            "Test": row.get("Question") or "Unnamed test",
            "Type": row.get("Section") or "Rubric test",
            "Status": row.get("Status") or "Unknown",
            "Score": row.get("Score", 0),
            "Maximum": row.get("Max Score", 0),
            "Details": row.get("Details") or "",
        }
        for row in rows
    ]


def _with_file_reports(
    job: dict | None,
    signature_name: str = "Grading Team",
) -> dict | None:
    """Backfill per-file reports for target jobs stored before nested summaries."""
    if job is None:
        return None
    summaries = job.get("summary") or []
    if not summaries:
        return job
    for summary in summaries:
        _refresh_email_copy(summary, signature_name)
        for file_report in summary.get("File Reports") or []:
            _refresh_email_copy(file_report, signature_name)
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for row in job.get("details") or []:
        source_name = str(row.get("Source File") or "").strip()
        candidate = str(row.get("Candidate") or "").strip()
        rubric_name = str(row.get("Rubric") or "").strip()
        if source_name and candidate:
            grouped.setdefault((candidate, source_name, rubric_name), []).append(row)
    if not grouped:
        return job
    by_candidate: dict[str, list[dict]] = {}
    for (candidate, source_name, rubric_name), rows in grouped.items():
        threshold = float(rows[0].get("Pass Percentage") or 70)
        has_execution_error = any(
            str(row.get("Status") or "") == "Execution Error" for row in rows
        )
        reports = summarize(
            rows,
            {candidate: "Execution error"} if has_execution_error else {},
            threshold,
            reference_nb=None,
        )
        if not reports:
            continue
        report = reports[0]
        report["Submission File"] = source_name
        report["Rubric"] = rubric_name
        report["Graded At"] = job.get("report_date") or ""
        report["Test Breakdown"] = _test_breakdown(rows)
        _refresh_email_copy(report, signature_name)
        by_candidate.setdefault(_candidate_key(candidate), []).append(report)
    for row in summaries:
        candidate = str(row.get("Candidate") or "").strip()
        if not row.get("File Reports"):
            row["File Reports"] = by_candidate.get(_candidate_key(candidate), [])
            continue
        for report in row["File Reports"]:
            if report.get("Test Breakdown"):
                continue
            source_name = str(report.get("Submission File") or "").strip()
            rubric_name = str(report.get("Rubric") or "").strip()
            rows = grouped.get((candidate, source_name, rubric_name), [])
            if not rows:
                rows = next(
                    (
                        matched
                        for (group_candidate, group_source, _rubric), matched in grouped.items()
                        if _candidate_key(group_candidate) == _candidate_key(candidate)
                        and group_source == source_name
                    ),
                    [],
                )
            report["Test Breakdown"] = _test_breakdown(rows)
    return job


def _completed_candidate_reports(
    repository: JobRepository,
    container_id: str,
    signature_name: str = "Grading Team",
) -> list[dict]:
    """Return the newest completed report row for each candidate identity."""
    reports: list[dict] = []
    seen: set[str] = set()
    for listing in repository.list(container_id):
        if listing.get("status") != "complete":
            continue
        job = _with_file_reports(
            repository.get(str(listing.get("id") or "")),
            signature_name,
        )
        for row in (job or {}).get("summary", []):
            key = _candidate_key(row.get("Candidate"))
            if key and key not in seen:
                reports.append(row)
                seen.add(key)
    return reports


def _start_grading_job(
    container_id: str,
    candidate_payloads: list[tuple[str, bytes]],
    background_tasks: BackgroundTasks,
    container_service: ContainerService,
    repository: JobRepository,
    worker: GradingWorker,
    settings: Settings,
):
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
            if not is_evaluation_target(container):
                raise HTTPException(status_code=409, detail="Only sub-containers can be evaluated")
            if not is_container_configured(container):
                raise HTTPException(status_code=409, detail="Container is not configured")
            candidate_limit = int(
                container.get("settings", {}).get("max_candidates", settings.max_candidates)
            )
            if len(candidate_payloads) > candidate_limit:
                raise HTTPException(
                    status_code=400,
                    detail=f"A maximum of {candidate_limit} candidates is allowed per job",
                )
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
                "candidate_names": [name for name, _content in candidate_payloads],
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
        int(container.get("settings", {}).get("worker_count", settings.default_grade_workers)),
    )
    return job


def _start_target_grading_job(
    container_id: str,
    container: dict,
    assignments: list[dict],
    assignment_data: dict[str, bytes],
    background_tasks: BackgroundTasks,
    repository: JobRepository,
    worker: GradingWorker,
    settings: Settings,
):
    try:
        for assignment in assignments:
            validate_submission_document(
                assignment["content"], assignment["source_name"]
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    candidates = list(dict.fromkeys(assignment["candidate"] for assignment in assignments))
    candidate_limit = int(
        container.get("settings", {}).get("max_candidates", settings.max_candidates)
    )
    if len(candidates) > candidate_limit:
        raise HTTPException(
            status_code=400,
            detail=f"A maximum of {candidate_limit} candidates is allowed per job",
        )
    job_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    rubric_count = len({int(item["rubric_index"]) for item in assignments})
    job = repository.create(
        job_id,
        {
            "id": job_id,
            "container_id": container_id,
            "container_revision": int(container.get("revision", 1)),
            "status": "running",
            "total": len(assignments),
            "completed": 0,
            "current": None,
            "summary": [],
            "details": [],
            "candidate_names": candidates,
            "rubric": {
                "name": f"{rubric_count} configured rubric(s)",
                "rubric_count": rubric_count,
            },
            "rubric_filename": container["rubric_filename"],
            "created_at": created_at,
            "updated_at": created_at,
        },
    )
    background_tasks.add_task(
        worker.run_target,
        job_id,
        assignments,
        assignment_data,
        container_id,
        int(container.get("settings", {}).get("worker_count", settings.default_grade_workers)),
    )
    return job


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
    return _start_grading_job(
        container_id,
        candidate_payloads,
        background_tasks,
        container_service,
        repository,
        worker,
        settings,
    )


@router.post("/grade/target", status_code=202)
def create_target_job(
    container_id: str,
    background_tasks: BackgroundTasks,
    target_link: str = Form(...),
    container_service: ContainerService = Depends(get_container_service),
    container_repository=Depends(get_container_repository),
    repository: JobRepository = Depends(get_job_repository),
    worker: GradingWorker = Depends(get_grading_worker),
    settings: Settings = Depends(get_settings),
):
    container = container_service.get(container_id)
    if container is None:
        raise HTTPException(status_code=404, detail="Container not found")
    parent_id = container.get("parent_id")
    if not parent_id:
        raise HTTPException(status_code=409, detail="Only sub-containers can be evaluated")
    if not is_container_configured(container):
        raise HTTPException(status_code=409, detail="Container is not configured")
    try:
        evaluation_matrix, assignment_data = container_service.load_evaluation_matrix(
            container_id
        )
    except ContainerNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerIntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Container configuration is invalid: {exc}",
        ) from exc
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    roster_service = CandidateRosterService(container_repository)
    roster = roster_service.get(parent_id)
    if not roster.get("candidates"):
        raise HTTPException(status_code=400, detail="Upload the candidate roster before using a target link")
    try:
        candidate_payloads = candidate_notebooks_from_target(
            target_link,
            roster["candidates"],
            settings,
            [rubric for rubric, _reference in evaluation_matrix],
        )
    except SubmissionSourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    reported = {
        _candidate_key(row.get("Candidate"))
        for row in _completed_candidate_reports(repository, container_id)
    }
    running: set[str] = set()
    running_jobs: list[dict] = []
    for listing in repository.list(container_id):
        if listing.get("status") != "running":
            continue
        job = repository.get(str(listing.get("id") or "")) or listing
        running_jobs.append(job)
        running.update(_candidate_key(name) for name in job.get("candidate_names", []))
    pending_payloads = [
        payload
        for payload in candidate_payloads
        if _candidate_key(payload["candidate"]) not in reported | running
    ]
    if not pending_payloads:
        if running_jobs:
            return running_jobs[0]
        completed = next(
            (
                _with_file_reports(repository.get(str(listing.get("id") or "")))
                for listing in repository.list(container_id)
                if listing.get("status") == "complete"
            ),
            None,
        )
        if completed is not None:
            return completed
        raise HTTPException(status_code=409, detail="No pending candidates are available for evaluation")
    assignments = []
    for payload in pending_payloads:
        rubric, reference = evaluation_matrix[int(payload["rubric_index"])]
        assignments.append({
            **payload,
            "rubric": rubric,
            "reference": reference,
        })
    return _start_target_grading_job(
        container_id,
        container,
        assignments,
        assignment_data,
        background_tasks,
        repository,
        worker,
        settings,
    )


@router.post("/grade/target/candidate/{candidate_email}", status_code=202)
def reevaluate_target_candidate(
    container_id: str,
    candidate_email: str,
    background_tasks: BackgroundTasks,
    container_service: ContainerService = Depends(get_container_service),
    container_repository=Depends(get_container_repository),
    repository: JobRepository = Depends(get_job_repository),
    worker: GradingWorker = Depends(get_grading_worker),
    settings: Settings = Depends(get_settings),
):
    """Re-evaluate one roster candidate from the configured submission folder."""
    container = container_service.get(container_id)
    if container is None:
        raise HTTPException(status_code=404, detail="Container not found")
    parent_id = container.get("parent_id")
    if not parent_id:
        raise HTTPException(status_code=409, detail="Only sub-containers can be evaluated")
    if not is_container_configured(container):
        raise HTTPException(status_code=409, detail="Container is not configured")

    target_link = str(
        (container.get("settings") or {}).get("folder_url_path") or ""
    ).strip()
    if not target_link:
        raise HTTPException(
            status_code=400,
            detail="Configure Folder Url Path in Eval Parameters before re-evaluating",
        )

    roster = CandidateRosterService(container_repository).get(parent_id)
    requested_key = str(candidate_email or "").strip().casefold()
    candidate = next(
        (
            item
            for item in roster.get("candidates", [])
            if str(item.get("email") or "").strip().casefold() == requested_key
        ),
        None,
    )
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found in roster")

    candidate_key = _candidate_key(candidate.get("email"))
    for listing in repository.list(container_id):
        if listing.get("status") != "running":
            continue
        running_job = repository.get(str(listing.get("id") or "")) or listing
        if candidate_key in {
            _candidate_key(name) for name in running_job.get("candidate_names", [])
        }:
            raise HTTPException(
                status_code=409,
                detail="Candidate is already being evaluated",
            )

    try:
        evaluation_matrix, assignment_data = container_service.load_evaluation_matrix(
            container_id
        )
        candidate_payloads = candidate_notebooks_from_target(
            target_link,
            [candidate],
            settings,
            [rubric for rubric, _reference in evaluation_matrix],
        )
    except ContainerNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ContainerIntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Container configuration is invalid: {exc}",
        ) from exc
    except SubmissionSourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    assignments = []
    for payload in candidate_payloads:
        rubric, reference = evaluation_matrix[int(payload["rubric_index"])]
        assignments.append({
            **payload,
            "rubric": rubric,
            "reference": reference,
        })
    return _start_target_grading_job(
        container_id,
        container,
        assignments,
        assignment_data,
        background_tasks,
        repository,
        worker,
        settings,
    )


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


@router.get("/jobs/reports")
def list_candidate_reports(
    container_id: str,
    repository: JobRepository = Depends(get_job_repository),
    container_service: ContainerService = Depends(get_container_service),
):
    if container_service.get(container_id) is None:
        raise HTTPException(status_code=404, detail="Container not found")
    return _completed_candidate_reports(
        repository,
        container_id,
        _container_signature(container_service, container_id),
    )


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
    return _with_file_reports(
        job,
        _container_signature(container_service, container_id),
    )
