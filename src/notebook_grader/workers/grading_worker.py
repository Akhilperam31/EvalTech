"""Background worker boundary for grading jobs."""

import logging

from ..repositories.job_repository import JobRepository
from ..repositories.container_repository import ContainerRepository
from ..services.grading_service import GradingService


logger = logging.getLogger(__name__)


class GradingWorker:
    def __init__(
        self,
        service: GradingService,
        repository: JobRepository,
        container_repository: ContainerRepository,
    ) -> None:
        self.service = service
        self.repository = repository
        self.container_repository = container_repository

    def _container_name(self, container_id: str) -> str:
        """Resolve the root container name used in candidate communications."""
        container = self.container_repository.get(container_id)
        if container is None:
            return "Grading Team"
        parent_id = container.get("parent_id")
        if parent_id:
            parent = self.container_repository.get(str(parent_id))
            if parent and str(parent.get("name") or "").strip():
                return str(parent["name"]).strip()
        return str(container.get("name") or "Grading Team").strip() or "Grading Team"

    def run(
        self,
        job_id,
        reference_name,
        reference_bytes,
        candidate_payloads,
        rubric,
        assignment_data,
        container_id,
        worker_count,
    ):
        try:
            self.service.execute(
                job_id,
                reference_name,
                reference_bytes,
                candidate_payloads,
                rubric,
                assignment_data,
                worker_count,
                self._container_name(container_id),
            )
        except Exception as exc:
            logger.exception("Grading job %s failed", job_id)
            self.repository.update(
                job_id,
                status="failed",
                current=None,
                error=f"{type(exc).__name__}: {str(exc)[:400]}",
            )
        finally:
            job = self.repository.get(job_id)
            if job is not None:
                try:
                    self.container_repository.record_job(container_id, job)
                except Exception:
                    logger.exception(
                        "Could not persist history for job %s in container %s",
                        job_id,
                        container_id,
                    )

    def run_target(
        self,
        job_id,
        assignments,
        assignment_data,
        container_id,
        worker_count,
    ):
        """Run a target-link job where each notebook has its own rubric/reference."""
        try:
            self.service.execute_target(
                job_id,
                assignments,
                assignment_data,
                worker_count,
                self._container_name(container_id),
            )
        except Exception as exc:
            logger.exception("Target grading job %s failed", job_id)
            self.repository.update(
                job_id,
                status="failed",
                current=None,
                error=f"{type(exc).__name__}: {str(exc)[:400]}",
            )
        finally:
            job = self.repository.get(job_id)
            if job is not None:
                try:
                    self.container_repository.record_job(container_id, job)
                except Exception:
                    logger.exception(
                        "Could not persist history for job %s in container %s",
                        job_id,
                        container_id,
                    )
