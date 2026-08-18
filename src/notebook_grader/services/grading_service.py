"""Batch grading orchestration independent of FastAPI."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

from ..config.settings import Settings
from ..repositories.job_repository import JobRepository
from .candidate_grading import grade_candidate
from .graph_grading import code_cells, output_images
from .notebook_execution import load_reference_notebook
from .reporting import summarize
from .rubric_service import prepare_rubric_for_reference, rubric_public_summary


class GradingService:
    def __init__(self, repository: JobRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings
        self._executor = ThreadPoolExecutor(
            max_workers=settings.max_grade_workers,
            thread_name_prefix="candidate-grader",
        )

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def execute(
        self,
        job_id,
        reference_name,
        reference_bytes,
        candidate_payloads,
        rubric,
        assignment_data=None,
        worker_count=None,
    ):
        reference_nb = self._executor.submit(
            load_reference_notebook,
            reference_bytes,
            reference_name,
            rubric["timeout_seconds"],
            assignment_data,
        ).result()
        reference_has_plots = any(output_images(cell) for cell in code_cells(reference_nb))
        active_rubric = prepare_rubric_for_reference(rubric, reference_has_plots)
        graph_config = active_rubric["graph_tests"]
        workers = self.settings.workers_for(len(candidate_payloads), requested=worker_count)
        self.repository.update(
            job_id, rubric=rubric_public_summary(active_rubric), workers=workers
        )
        results = {}
        payloads = iter(candidate_payloads)
        futures = {}

        def submit_next() -> bool:
            try:
                name, content = next(payloads)
            except StopIteration:
                return False
            future = self._executor.submit(
                grade_candidate,
                name,
                content,
                active_rubric,
                reference_nb,
                graph_config,
                assignment_data,
            )
            futures[future] = name
            return True

        for _ in range(workers):
            if not submit_next():
                break

        completed = 0
        while futures:
            done, _pending = wait(tuple(futures), return_when=FIRST_COMPLETED)
            for future in done:
                futures.pop(future)
                name, rows, error = future.result()
                results[name] = (rows, error)
                completed += 1
                self.repository.update(job_id, completed=completed, current=name)
                submit_next()

        details = []
        execution_errors = {}
        for name, _content in candidate_payloads:
            rows, error = results[name]
            details.extend(rows)
            if error:
                execution_errors[name] = error
        now = datetime.now().astimezone()
        report_date = now.strftime("%Y-%m-%d %H:%M")
        summary = summarize(
            details,
            execution_errors,
            active_rubric["pass_percentage"],
            reference_nb=reference_nb,
        )
        for row in summary:
            row["Graded At"] = report_date
        self.repository.update(
            job_id,
            status="complete",
            current=None,
            summary=summary,
            details=details,
            report_date=report_date,
            report_stamp=now.strftime("%Y-%m-%d_%H%M"),
        )
