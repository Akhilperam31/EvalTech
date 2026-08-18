"""Parent-container candidate roster endpoints."""

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from ...repositories.container_repository import ContainerNotFoundError
from ...services.candidate_roster import (
    CandidateRosterService,
    SubmissionSourceError,
    build_evaluation_report_workbook,
)
from ...services.container_service import (
    ContainerHierarchyError,
    ContainerValidationError,
)
from ..dependencies import get_container_repository, get_settings
from ..schemas import (
    CandidateRosterResponse,
    CandidateRosterUpdateRequest,
    CandidateSubmissionCheckResponse,
    EvaluationReportExportRequest,
)
from ..uploads import UploadLimitError, read_uploads


router = APIRouter(prefix="/containers/{parent_id}", tags=["candidates"])


def _roster_service(repository=Depends(get_container_repository)) -> CandidateRosterService:
    return CandidateRosterService(repository)


def _translate_parent_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ContainerNotFoundError):
        return HTTPException(status_code=404, detail="Container not found")
    return HTTPException(status_code=409, detail=str(exc))


@router.get("/candidate-roster", response_model=CandidateRosterResponse, include_in_schema=False)
@router.get("/candidates", response_model=CandidateRosterResponse)
def get_candidate_roster(
    parent_id: str,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        return roster.get(parent_id)
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc


@router.put("/candidate-roster", response_model=CandidateRosterResponse, include_in_schema=False)
@router.put("/candidates", response_model=CandidateRosterResponse)
async def replace_candidate_roster(
    parent_id: str,
    file: UploadFile = File(...),
    roster: CandidateRosterService = Depends(_roster_service),
    settings=Depends(get_settings),
):
    try:
        uploaded = await read_uploads(
            [file],
            per_file_limit=settings.max_artifact_bytes,
            total_limit=settings.max_artifact_bytes,
            label="Candidate roster",
        )
        filename, content = uploaded[0]
        return roster.replace(parent_id, filename, content)
    except UploadLimitError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc


@router.put("/candidates/rows", response_model=CandidateRosterResponse)
def update_candidate_rows(
    parent_id: str,
    payload: CandidateRosterUpdateRequest,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        return roster.replace_rows(
            parent_id,
            [candidate.model_dump() for candidate in payload.candidates],
        )
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc


@router.post(
    "/subcontainers/{subcontainer_id}/submissions/check",
    response_model=CandidateSubmissionCheckResponse,
)
def check_candidate_submissions(
    parent_id: str,
    subcontainer_id: str,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        return roster.check_submissions(parent_id, subcontainer_id)
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SubmissionSourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc


@router.get(
    "/subcontainers/{subcontainer_id}/submissions/status",
    response_model=CandidateSubmissionCheckResponse,
)
def get_candidate_submission_status(
    parent_id: str,
    subcontainer_id: str,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        return roster.get_submission_status(parent_id, subcontainer_id)
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc


@router.get("/subcontainers/{subcontainer_id}/submissions/download")
def download_candidate_submissions(
    parent_id: str,
    subcontainer_id: str,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        content = roster.download_submissions(parent_id, subcontainer_id)
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SubmissionSourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="submission-management.xlsx"'
        },
    )


@router.post("/subcontainers/{subcontainer_id}/evaluation-report/download")
def download_evaluation_report(
    parent_id: str,
    subcontainer_id: str,
    payload: EvaluationReportExportRequest,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        # Validate that the requested parent/sub-container scope exists.
        roster.get_submission_status(parent_id, subcontainer_id)
        content = build_evaluation_report_workbook(payload.columns, payload.rows)
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="evaluation-report.xlsx"'},
    )


@router.get("/candidates/download")
def download_candidate_roster(
    parent_id: str,
    roster: CandidateRosterService = Depends(_roster_service),
):
    try:
        content = roster.download(parent_id)
    except ContainerValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ContainerNotFoundError, ContainerHierarchyError) as exc:
        raise _translate_parent_error(exc) from exc
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="candidate-roster.xlsx"'},
    )
