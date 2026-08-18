"""Batch grading orchestration independent of FastAPI."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

from ..config.settings import Settings
from ..repositories.job_repository import JobRepository
from .ai_feedback import AIFeedbackService
from .candidate_grading import grade_candidate
from .graph_grading import code_cells, output_images
from .notebook_execution import load_reference_notebook
from .reporting import summarize
from .rubric_service import prepare_rubric_for_reference, rubric_public_summary


class GradingService:
    def __init__(self, repository: JobRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings
        self.ai_feedback = AIFeedbackService(
            settings.openai_api_key,
            settings.openai_feedback_model,
            settings.openai_feedback_timeout_seconds,
        )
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
        container_name="Grading Team",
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
            signature_name=container_name,
        )
        for row in summary:
            row["Graded At"] = report_date
            row["Submission File"] = row.get("Candidate") or "submission.ipynb"
            row["Rubric"] = active_rubric["name"]
            row["Test Breakdown"] = [
                {
                    "Test": detail.get("Question") or "Unnamed test",
                    "Type": detail.get("Section") or "Rubric test",
                    "Status": detail.get("Status") or "Unknown",
                    "Score": detail.get("Score", 0),
                    "Maximum": detail.get("Max Score", 0),
                    "Details": detail.get("Details") or "",
                    "Reference Solution": detail.get("Reference Solution") or "",
                }
                for detail in details
                if detail.get("Candidate") == row.get("Candidate")
            ]
        self.ai_feedback.enrich(
            summary,
            details,
            (
                {"candidate": name, "filename": name, "content": content}
                for name, content in candidate_payloads
            ),
            container_name,
        )
        self.repository.update(
            job_id,
            status="complete",
            current=None,
            summary=summary,
            details=details,
            report_date=report_date,
            report_stamp=now.strftime("%Y-%m-%d_%H%M"),
        )

    def execute_target(
        self,
        job_id,
        assignments,
        assignment_data=None,
        worker_count=None,
        container_name="Grading Team",
    ):
        """Grade rubric-matched target notebooks and aggregate by candidate email."""
        prepared: dict[int, tuple[dict, object]] = {}
        for assignment in assignments:
            rubric_index = int(assignment["rubric_index"])
            if rubric_index in prepared:
                continue
            rubric = assignment["rubric"]
            reference_name, reference_bytes = assignment["reference"]
            reference_nb = self._executor.submit(
                load_reference_notebook,
                reference_bytes,
                reference_name,
                rubric["timeout_seconds"],
                assignment_data,
            ).result()
            reference_has_plots = any(
                output_images(cell) for cell in code_cells(reference_nb)
            )
            prepared[rubric_index] = (
                prepare_rubric_for_reference(rubric, reference_has_plots),
                reference_nb,
            )

        workers = self.settings.workers_for(len(assignments), requested=worker_count)
        self.repository.update(
            job_id,
            rubric={
                "name": f"{len(prepared)} configured rubric(s)",
                "rubric_count": len(prepared),
            },
            workers=workers,
        )
        pending = iter(enumerate(assignments))
        futures = {}

        def submit_next() -> bool:
            try:
                assignment_index, assignment = next(pending)
            except StopIteration:
                return False
            active_rubric, reference_nb = prepared[int(assignment["rubric_index"])]
            future = self._executor.submit(
                grade_candidate,
                assignment["candidate"],
                assignment["content"],
                active_rubric,
                reference_nb,
                active_rubric["graph_tests"],
                assignment_data,
            )
            futures[future] = (assignment_index, assignment, active_rubric)
            return True

        for _ in range(workers):
            if not submit_next():
                break

        results: dict[int, tuple[list[dict], object, dict]] = {}
        completed = 0
        while futures:
            done, _pending = wait(tuple(futures), return_when=FIRST_COMPLETED)
            for future in done:
                assignment_index, assignment, active_rubric = futures.pop(future)
                _candidate, rows, error = future.result()
                for row in rows:
                    row["Rubric"] = active_rubric["name"]
                    row["Source File"] = assignment["source_name"]
                    row["Pass Percentage"] = float(active_rubric["pass_percentage"])
                results[assignment_index] = (rows, error, active_rubric)
                completed += 1
                self.repository.update(
                    job_id,
                    completed=completed,
                    current=assignment["candidate"],
                )
                submit_next()

        details: list[dict] = []
        execution_errors: dict[str, object] = {}
        thresholds: list[float] = []
        file_reports: dict[str, list[dict]] = {}
        for assignment_index, assignment in enumerate(assignments):
            rows, error, active_rubric = results[assignment_index]
            details.extend(rows)
            thresholds.append(float(active_rubric["pass_percentage"]))
            if error:
                execution_errors[assignment["candidate"]] = error
            individual_errors = (
                {assignment["candidate"]: error} if error else {}
            )
            individual = summarize(
                rows,
                individual_errors,
                float(active_rubric["pass_percentage"]),
                reference_nb=prepared[int(assignment["rubric_index"])][1],
                signature_name=container_name,
            )[0]
            individual["Submission File"] = assignment["source_name"]
            individual["Rubric"] = active_rubric["name"]
            individual["Test Breakdown"] = [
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
            file_reports.setdefault(assignment["candidate"], []).append(individual)
        now = datetime.now().astimezone()
        report_date = now.strftime("%Y-%m-%d %H:%M")
        summary = summarize(
            details,
            execution_errors,
            max(thresholds, default=70.0),
            reference_nb=None,
            signature_name=container_name,
        )
        for row in summary:
            row["Graded At"] = report_date
            row["File Reports"] = file_reports.get(row["Candidate"], [])
            for file_report in row["File Reports"]:
                file_report["Graded At"] = report_date
        self.ai_feedback.enrich(
            summary,
            details,
            (
                {
                    "candidate": assignment["candidate"],
                    "filename": assignment["source_name"],
                    "content": assignment["content"],
                }
                for assignment in assignments
            ),
            container_name,
        )
        self.repository.update(
            job_id,
            status="complete",
            current=None,
            summary=summary,
            details=details,
            report_date=report_date,
            report_stamp=now.strftime("%Y-%m-%d_%H%M"),
        )
