from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ...services.rubric_service import (
    DEFAULT_RUBRIC_PATH,
    SAMPLE_TEMPLATE_PATH,
    RubricError,
    load_rubric_from_path,
    rubric_public_summary,
)


router = APIRouter(prefix="/rubrics", tags=["rubrics"])


@router.get("/default")
def get_default_rubric():
    try:
        rubric = load_rubric_from_path()
    except RubricError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"summary": rubric_public_summary(rubric), "path": DEFAULT_RUBRIC_PATH.name}


def _yaml_download(path, missing_message):
    if not path.is_file():
        raise HTTPException(status_code=404, detail=missing_message)
    return FileResponse(path, media_type="application/x-yaml", filename=path.name)


@router.get("/default/download")
def download_default_rubric():
    return _yaml_download(DEFAULT_RUBRIC_PATH, "Default rubric not found")


@router.get("/example/download")
def download_example_rubric():
    return _yaml_download(SAMPLE_TEMPLATE_PATH, "Sample template not found")
