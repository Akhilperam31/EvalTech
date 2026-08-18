"""Bounded multipart upload readers shared by API routes."""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import UploadFile


class UploadLimitError(ValueError):
    """Raised when a multipart payload exceeds a configured byte limit."""


async def read_uploads(
    uploads: Iterable[UploadFile],
    *,
    per_file_limit: int,
    total_limit: int,
    label: str = "Artifact",
) -> list[tuple[str, bytes]]:
    """Read upload streams in chunks while enforcing per-file and batch limits."""
    payloads: list[tuple[str, bytes]] = []
    total = 0
    for upload in uploads:
        chunks: list[bytes] = []
        size = 0
        while True:
            chunk = await upload.read(min(1024 * 1024, per_file_limit + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            total += len(chunk)
            if size > per_file_limit:
                raise UploadLimitError(
                    f"{label} exceeds the {per_file_limit // (1024 * 1024)} MB file limit: "
                    f"{upload.filename or 'unnamed file'}"
                )
            if total > total_limit:
                raise UploadLimitError(
                    f"Uploaded {label.lower()} files exceed the combined "
                    f"{total_limit // (1024 * 1024)} MB limit"
                )
        payloads.append((upload.filename or "", b"".join(chunks)))
    return payloads
