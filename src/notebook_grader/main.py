"""FastAPI application factory."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api.routes import candidate_rosters, containers, frontend, jobs, rubrics, system
from .config.settings import Settings, configure_runtime, get_settings
from .repositories.container_repository import (
    ContainerRepository,
    FileSystemContainerRepository,
)
from .repositories.job_repository import FileSystemJobRepository, JobRepository
from .services.container_service import ContainerService
from .services.grading_service import GradingService
from .workers.grading_worker import GradingWorker


def create_app(
    settings: Settings | None = None,
    repository: JobRepository | None = None,
    container_repository: ContainerRepository | None = None,
) -> FastAPI:
    configure_runtime()
    settings = settings or get_settings()
    container_repository = container_repository or FileSystemContainerRepository(
        settings.container_storage_dir
    )
    repository = repository or FileSystemJobRepository(settings.container_storage_dir)
    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    source_frontend_dir = settings.frontend_dir.resolve()
    built_frontend_dir = source_frontend_dir / "dist"
    app.state.frontend_dir = (
        built_frontend_dir
        if (built_frontend_dir / "index.html").is_file()
        else source_frontend_dir
    )
    app.state.job_repository = repository
    app.state.container_repository = container_repository
    app.state.container_service = ContainerService(container_repository, settings)
    grading_service = GradingService(repository, settings)
    app.state.grading_service = grading_service
    app.state.grading_worker = GradingWorker(
        grading_service, repository, container_repository
    )
    app.add_event_handler("shutdown", grading_service.close)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )
    app.include_router(system.router, prefix="/api")
    app.include_router(rubrics.router, prefix="/api")
    app.include_router(containers.router, prefix="/api")
    app.include_router(candidate_rosters.router, prefix="/api")
    app.include_router(jobs.router, prefix="/api")
    app.include_router(frontend.router)
    assets_dir = app.state.frontend_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    app.mount(
        "/static",
        StaticFiles(directory=app.state.frontend_dir),
        name="static",
    )
    return app


app = create_app()
