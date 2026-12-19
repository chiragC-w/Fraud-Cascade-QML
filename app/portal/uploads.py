"""Temporary validated CSV previews. Only an opaque key enters the session."""

import secrets
from dataclasses import dataclass

from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile, UploadedFile
from services import workspace as ws

from desk import datasets


@dataclass(frozen=True)
class Preview:
    workspace: str
    name: str
    raw: bytes
    count: int
    repeats: int
    sample: list[dict]
    synthetic: bool

    def submit(self, manual: bool, staff: bool) -> tuple[str, bool]:
        fields = {"kind": "samples" if self.synthetic else "upload"}
        if manual:
            fields["manual"] = "yes"
        return ws.submit(fields, SimpleUploadedFile(self.name, self.raw), staff)


def stage(file: UploadedFile | None, synthetic: bool) -> str:
    if synthetic:
        name, raw = "synthetic-sample.csv", ws.sample_csv().encode()
    elif file:
        if file.size > 10_000_000:
            raise ValueError("Choose a CSV of up to 10 MB.")
        name, raw = file.name, file.read()
    else:
        raise ValueError("Choose a CSV file or load the synthetic sample.")
    rows = datasets.upload(raw)
    unique = {(r["Time"], r["Amount"], *r["V"]) for r in rows}
    preview = Preview(
        ws.store().workspace,
        name,
        raw,
        len(rows),
        len(rows) - len(unique),
        rows[:5],
        synthetic,
    )
    token = secrets.token_hex(24)
    caches["uploads"].set(token, preview)
    return token


def lookup(token: str) -> Preview | None:
    preview = caches["uploads"].get(token) if token else None
    if preview and preview.workspace == ws.store().workspace:
        return preview
    return None


def discard(token: str) -> None:
    if token:
        caches["uploads"].delete(token)
