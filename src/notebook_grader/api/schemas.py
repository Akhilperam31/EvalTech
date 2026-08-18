"""HTTP response contracts for the notebook-grader API."""

from pydantic import BaseModel, ConfigDict


class CandidateRosterEntryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    employee_id: str
    email: str
    lob: str


class CandidateRosterResponse(BaseModel):
    filename: str | None = None
    uploaded_at: str | None = None
    candidates: list[CandidateRosterEntryResponse]


class CandidateRosterUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[CandidateRosterEntryResponse]


class CandidateSubmissionResult(BaseModel):
    email: str
    submitted: bool
    updated_on: str


class CandidateSubmissionCheckResponse(BaseModel):
    checked_at: str | None
    results: list[CandidateSubmissionResult]


class EvaluationReportExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    columns: list[str]
    rows: list[dict[str, str]]
