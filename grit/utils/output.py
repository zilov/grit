"""Pipeline step output formatting via rich."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

console = Console()


@contextmanager
def tee_console(path: Path | None) -> Iterator[None]:
    """Copy everything printed to ``console`` inside the block (logs included) into *path*."""
    if path is None:
        yield
        return
    nested = console.record
    skip = len(console.export_text(clear=False)) if nested else 0
    console.record = True
    try:
        yield
    finally:
        path.write_text(console.export_text(clear=not nested)[skip:])
        console.record = nested


def shorten_path(path: Path, workdir: Path) -> str:
    """Return *path* with the *workdir* prefix replaced by ``{workdir}`` for table display."""
    try:
        return f"{{workdir}}/{path.relative_to(workdir)}"
    except ValueError:
        return str(path)


def print_step_header(ticket_id: str, tol_id: str, step_name: str) -> None:
    """Prints a step header in the project's canonical style."""
    title = f"  {ticket_id} | {tol_id} | Step: {step_name}  "
    console.print(Panel(title, style="bold cyan"))


def print_next_step(func_name: str) -> None:
    console.print(f"\n[dim]Next step: {func_name}[/dim]")


def print_done(message: str) -> None:
    console.print(f"\n[bold green]Done:[/bold green] {message}")


def print_tip(message: str) -> None:
    console.print(f"\n[bold yellow]Tip:[/bold yellow] {message}")


def print_curation_results(tracker, workdir, tol_id: str, curated_dir=None) -> None:
    """Print a 'Curation Results' panel with data parsed from step output files."""
    from grit.utils.result_parsers import collect_curation_results

    r = collect_curation_results(tracker, workdir, tol_id, curated_dir=curated_dir)
    if not r.has_any():
        return

    lines = []

    if r.autosomes is not None:
        lines.append(f"[bold]Autosomes    :[/bold] {r.autosomes}")
    if r.allosomes:
        lines.append(f"[bold]Allosomes    :[/bold] {r.allosomes}")
    if r.b_chromosomes:
        lines.append(f"[bold]B chromosomes:[/bold] {r.b_chromosomes}")

    if r.cuts is not None:
        lines.append(f"[bold]Curation     :[/bold] {r.breaks} breaks, {r.cuts + r.joins} joins")

    if r.sex_matches:
        matches_str = "  ".join(f"{s} ({c})" for s, c in r.sex_matches)
        lines.append(f"[bold]Sex matches  :[/bold] {matches_str}")

    if r.completeness_text:
        lines.append(f"[bold]Completeness :[/bold]\n{r.completeness_text}")

    if r.qv_text:
        lines.append(f"[bold]QV           :[/bold]\n{r.qv_text}")

    if r.busco_summary:
        lines.append(f"[bold]BUSCO curated ({r.busco_lineage}):[/bold] {escape(r.busco_summary)}")

    console.print("\n".join(lines))
