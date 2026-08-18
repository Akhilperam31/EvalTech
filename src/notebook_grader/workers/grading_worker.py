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
