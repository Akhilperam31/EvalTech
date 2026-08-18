from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse


router = APIRouter(include_in_schema=False)


def _frontend_file(request: Request, name: str) -> FileResponse:
    frontend_dir = request.app.state.frontend_dir
    path = (frontend_dir / name).resolve()
    if frontend_dir not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(path)


@router.get("/")
def serve_index(request: Request):
    return _frontend_file(request, "index.html")


@router.get("/containers/{parent_id}")
def serve_parent_container_page(request: Request, parent_id: str):
    return _frontend_file(request, "index.html")


@router.get("/containers/{parent_id}/subcontainers/{subcontainer_id}")
def serve_subcontainer_page(
    request: Request, parent_id: str, subcontainer_id: str
):
    return _frontend_file(request, "index.html")

