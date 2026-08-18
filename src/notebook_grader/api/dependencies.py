"""FastAPI dependency providers for application components."""

from fastapi import Request

from ..config.settings import Settings
from ..repositories.container_repository import ContainerRepository
from ..repositories.job_repository import JobRepository
from ..services.container_service import ContainerService
from ..workers.grading_worker import GradingWorker


def get_job_repository(request: Request) -> JobRepository:
    return request.app.state.job_repository


def get_container_repository(request: Request) -> ContainerRepository:
    return request.app.state.container_repository


def get_container_service(request: Request) -> ContainerService:
    return request.app.state.container_service


def get_grading_worker(request: Request) -> GradingWorker:
    return request.app.state.grading_worker


def get_settings(request: Request) -> Settings:
    return request.app.state.settings
