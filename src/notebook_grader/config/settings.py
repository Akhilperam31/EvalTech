"""Validated application settings loaded from environment variables."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


_SOURCE_PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROJECT_ROOT = next(
    (
        candidate.resolve()
        for candidate in (_SOURCE_PROJECT_ROOT, Path.cwd())
        if (candidate / "frontend").is_dir()
    ),
    _SOURCE_PROJECT_ROOT,
)
DEFAULT_CONTAINER_STORAGE_DIR = PROJECT_ROOT / "storage" / "containers"
load_dotenv(PROJECT_ROOT / ".env", override=False)


@dataclass(frozen=True, slots=True)
class Settings:
    app_name: str = "Notebook Grader API"
    frontend_dir: Path = PROJECT_ROOT / "frontend"
    container_storage_dir: Path = DEFAULT_CONTAINER_STORAGE_DIR
    default_grade_workers: int = 2
    max_grade_workers: int = 8
    max_candidates: int = 50
    max_datasets_per_container: int = 20
    max_artifact_bytes: int = 25 * 1024 * 1024
    max_container_bytes: int = 100 * 1024 * 1024
    max_job_bytes: int = 100 * 1024 * 1024
    openai_api_key: str | None = field(default=None, repr=False)
    openai_feedback_model: str = "gpt-4o"
    openai_feedback_timeout_seconds: float = 60.0
    cors_origins: tuple[str, ...] = (
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5173",
    )

    def workers_for(self, total: int, requested: int | None = None) -> int:
        if requested is None:
            raw = os.getenv("GRADE_WORKERS", str(self.default_grade_workers))
            try:
                requested = int(raw)
            except ValueError:
                requested = self.default_grade_workers
        requested = max(1, min(requested, self.max_grade_workers))
        return max(1, min(requested, total or 1))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    raw_origins = os.getenv("FRONTEND_ORIGINS")
    storage_dir = Path(
        os.getenv("CONTAINER_STORAGE_DIR", str(DEFAULT_CONTAINER_STORAGE_DIR))
    ).expanduser()
    openai_settings = {
        "openai_api_key": os.getenv("OPENAI_API_KEY"),
        "openai_feedback_model": os.getenv("OPENAI_FEEDBACK_MODEL", "gpt-4o"),
    }
    if raw_origins is None:
        return Settings(container_storage_dir=storage_dir, **openai_settings)
    origins = tuple(origin.strip() for origin in raw_origins.split(",") if origin.strip())
    return Settings(
        container_storage_dir=storage_dir,
        cors_origins=origins,
        **openai_settings,
    )


def configure_runtime() -> None:
    """Configure plotting and numeric libraries before notebook workers start."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("MKL_NUM_THREADS", "1")
    os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")
