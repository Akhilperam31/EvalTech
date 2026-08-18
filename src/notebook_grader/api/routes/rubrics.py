from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ...services.rubric_service import (
    DEFAULT_RUBRIC_PATH,
    SAMPLE_TEMPLATE_PATH,
    RubricError,
    load_rubric_from_path,
    normalize_rubric,
    parse_rubric_yaml_bytes,
    rubric_public_summary,
)
from ..dependencies import get_settings
from ..uploads import UploadLimitError, read_uploads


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


@router.post("/parse")
async def parse_uploaded_rubric(
    file: UploadFile = File(...),
    settings=Depends(get_settings),
):
    """Validate a user rubric and return its editable YAML fields unchanged."""
    filename = file.filename or ""
    if Path(filename).suffix.lower() not in {".yaml", ".yml"}:
        raise HTTPException(status_code=400, detail="Rubric file must use a .yaml or .yml extension")
    try:
        uploaded = await read_uploads(
            [file],
            per_file_limit=settings.max_artifact_bytes,
            total_limit=settings.max_artifact_bytes,
            label="Rubric",
        )
        document = parse_rubric_yaml_bytes(uploaded[0][1])
        normalize_rubric(document)
        return {"rubric": document, "filename": filename}
    except UploadLimitError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except RubricError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
