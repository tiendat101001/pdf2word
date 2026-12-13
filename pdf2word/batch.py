"""Plan output names and convert many files in parallel (one process per core)."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .core import Note, Report, ScanError, convert


def find_pdfs(inputs: list[str]) -> list[Path]:
    found: list[Path] = []
    for item in map(Path, inputs):
        found += sorted(item.rglob("*.pdf")) if item.is_dir() else [item]
    return found


def plan(pdfs: list[Path], outdir: Path | None) -> list[tuple[str, str]]:
    """Choose output paths without overwriting existing files or each other."""
    jobs, taken = [], set()
    for pdf in pdfs:
        folder = outdir or pdf.parent
        out, n = folder / f"{pdf.stem}.docx", 1
        while out.exists() or out in taken:
            n += 1
            out = folder / f"{pdf.stem} ({n}).docx"
        taken.add(out)
        jobs.append((str(pdf), str(out)))
    return jobs


def safe_convert(job: tuple[str, str]) -> Report:
    try:
        return convert(*job)
    except Exception as exc:  # one bad file must not stop the batch
        report = Report(job[0], job[1])
        report.warnings.append(Note("scan") if isinstance(exc, ScanError) else Note("failed", detail=str(exc)))
        return report


def run(jobs: list[tuple[str, str]], workers: int):
    """Yield a report per file as each finishes."""
    if len(jobs) == 1:
        yield safe_convert(jobs[0])
        return
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        for done in as_completed([pool.submit(safe_convert, j) for j in jobs]):
            yield done.result()
