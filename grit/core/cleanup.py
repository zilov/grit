"""Cleanup disk space for done curation tickets."""

from __future__ import annotations

import logging
import re
import shlex
import shutil
from pathlib import Path

import rich_click as click
from rich.table import Table

from grit.core.registry import RegistryManager
from grit.core.run_tracker import RunTracker
from grit.utils.helpers import BsubSubmissionError, _submit_bsub, build_bsub_opts
from grit.utils.output import console, shorten_path

log = logging.getLogger(__name__)

# (kind, path); kind: "delete" | "truncate" | "gzip"
CleanupAction = tuple[str, Path]

# Step dirs where we keep only the latest canonical run and delete older ones.
_STEPS_KEEP_LATEST = [
    "pretext_to_asm",
    "hic_remapping",
    "hic_remapping_hap2",
    "rename_and_orient",
    "fastga",
    "find_reference",
    "qv",
    "busco_curated",
    "busco_synteny",
    "microchromosome_second_shot",
    "microchromosome_combine",
    "pretext_to_asm_recurate",
    "pretext_to_asm_recurate_hap2",
    "blast_contaminants",
    "rename_and_orient_hap2",
]

# BUSCO scratch inside a kept busco run dir (run_* directly in it, or under
# busco_out/); the short_summary files and run_*/full_table.tsv stay.
_BUSCO_SCRATCH_GLOBS = ["busco_downloads", "logs"] + [
    f"{prefix}run_*/{scratch}"
    for prefix in ("", "*/")
    for scratch in ("hmmer_output", "miniprot_output", "busco_sequences", ".bbtools_output")
]

# Files in workdir root to delete.
_WORKDIR_FILES_TO_DELETE = ["original.fa"]


def _size_bytes(path: Path) -> int | None:
    """Return apparent size in bytes via du --apparent-size (accurate on Lustre), or None."""
    import subprocess

    try:
        result = subprocess.run(
            ["du", "-sb", "--apparent-size", str(path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return int(result.stdout.split()[0])
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return None


def _fmt_size(num_bytes: int | None) -> str:
    """Return a human-readable size (e.g. ``3.9G``) for a byte count, or ``?`` if unknown."""
    if num_bytes is None:
        return "?"
    size = float(num_bytes)
    for unit in ("B", "K", "M", "G", "T"):
        if size < 1024:
            return f"{size:.1f}{unit}" if unit != "B" else f"{int(size)}{unit}"
        size /= 1024
    return f"{size:.1f}P"


def _latest_run_dir(tracker: RunTracker, step: str, step_dir: Path) -> Path | None:
    """Return the run_dir to keep: tracker's latest success, or the last settled dir on disk."""
    tracked = tracker.latest_run_dir(step, include_started=False)
    if tracked and tracked.exists():
        return tracked
    statuses = tracker.run_dir_statuses(step)
    subdirs = sorted(
        d
        for d in step_dir.iterdir()
        if d.is_dir() and statuses.get(d.name) not in ("untracked", "started")
    )
    return subdirs[-1] if subdirs else None


def _is_fastk_index_file(name: str) -> bool:
    """True for FastK per-thread index files (``*.ktab.N`` / ``*.post.N``) and FastGA db files."""
    return ".ktab." in name or ".post." in name or name.endswith((".bps", ".gix", ".1gdb"))


def _is_within(path: Path, ancestors: set[Path]) -> bool:
    """True if any of *path*'s parent directories is already in *ancestors*."""
    return any(parent in ancestors for parent in path.parents)


def plan_cleanup(workdir: Path, tol_id: str, tracker: RunTracker) -> list[CleanupAction]:
    """Return a list of (kind, path) actions that would be applied for this workdir."""
    actions: list[CleanupAction] = []

    # 1. Older run dirs (keep only latest per step)
    kept_dirs: dict[str, Path] = {}
    extra_hic = sorted(
        d.name
        for d in workdir.glob("hic_remapping_hap*")
        if re.fullmatch(r"hic_remapping_hap\d+", d.name)
    )
    for step in _STEPS_KEEP_LATEST + [s for s in extra_hic if s not in _STEPS_KEEP_LATEST]:
        step_dir = workdir / step
        if not step_dir.is_dir():
            continue
        keep = _latest_run_dir(tracker, step, step_dir)
        if keep:
            kept_dirs[step] = keep
        for subdir in sorted(step_dir.iterdir()):
            if not subdir.is_dir():
                continue
            if keep and subdir.resolve() == keep.resolve():
                # Still delete Nextflow scratch inside the kept run dir
                work_dir = subdir / "work"
                if work_dir.is_dir():
                    actions.append(("delete", work_dir))
                nf_dir = subdir / ".nextflow"
                if nf_dir.is_dir():
                    actions.append(("delete", nf_dir))
                for nf_log in subdir.glob(".nextflow.log*"):
                    if nf_log.is_file():
                        actions.append(("delete", nf_log))
            else:
                actions.append(("delete", subdir))

    # 1b. FastK / FastGA index files inside any kept run dir (any step)
    for kept_dir in kept_dirs.values():
        if not kept_dir.is_dir():
            continue
        for f in kept_dir.iterdir():
            if f.is_file() and _is_fastk_index_file(f.name):
                actions.append(("delete", f))

    # 1c. find_reference kept dir: truncate the used reference, delete the rest
    ref_kept_dir = kept_dirs.get("find_reference")
    if ref_kept_dir and ref_kept_dir.is_dir():
        for f in ref_kept_dir.iterdir():
            if not f.is_file():
                continue
            if _is_fastk_index_file(f.name):
                continue  # already handled in 1b
            if f.name.endswith("_reheader.fna"):
                if f.stat().st_size > 0:
                    actions.append(("truncate", f))
            else:
                actions.append(("delete", f))

    # 1d. pretext_to_asm kept dir: gzip the curated fasta outputs
    ptoa_kept_dir = kept_dirs.get("pretext_to_asm")
    if ptoa_kept_dir and ptoa_kept_dir.is_dir():
        for f in sorted(ptoa_kept_dir.glob("*.fa")):
            if f.is_file() and f.stat().st_size > 0:
                actions.append(("gzip", f))

    # 1e. fastga kept dir: delete untracked intermediates (DotPrep output stays), gzip the PAF
    fastga_scratch = ("_add_NM.paf", "_add_NM.delta", ".1aln")
    fastga_kept_dir = kept_dirs.get("fastga")
    if fastga_kept_dir and fastga_kept_dir.is_dir():
        for f in sorted(fastga_kept_dir.iterdir()):
            if f.name in ("tmp", "tmp2") or f.name.endswith(fastga_scratch):
                actions.append(("delete", f))
            elif f.is_file() and f.name.endswith("FastGA.paf") and f.stat().st_size > 0:
                actions.append(("gzip", f))

    # 1f. busco kept dirs: delete BUSCO's per-gene scratch (thousands of files)
    for step in ("busco_curated", "busco_synteny"):
        busco_kept_dir = kept_dirs.get(step)
        if busco_kept_dir and busco_kept_dir.is_dir():
            for pattern in _BUSCO_SCRATCH_GLOBS:
                actions.extend(("delete", p) for p in sorted(busco_kept_dir.glob(pattern)))

    # 2. Any remaining Nextflow scratch (work/, .nextflow/, .nextflow.log*) at any
    # depth not already covered above. Skip anything already nested under a path
    # slated for full deletion in section 1 (e.g. work/ inside an old, non-kept
    # run dir) — it'll be removed along with its parent and would otherwise error
    # as "already gone" when the plan tries to delete it a second time.
    already_deleted = {p for kind, p in actions if kind == "delete"}
    for work_dir in workdir.rglob("work"):
        if (
            work_dir.is_dir()
            and work_dir not in already_deleted
            and not _is_within(work_dir, already_deleted)
        ):
            # Only include if it looks like a Nextflow work dir (has hash subdirs)
            children = list(work_dir.iterdir())
            if children and all(len(c.name) == 2 for c in children if c.is_dir()):
                actions.append(("delete", work_dir))

    for nf_dir in workdir.rglob(".nextflow"):
        if (
            nf_dir.is_dir()
            and nf_dir not in already_deleted
            and not _is_within(nf_dir, already_deleted)
        ):
            actions.append(("delete", nf_dir))

    for nf_log in workdir.rglob(".nextflow.log*"):
        if (
            nf_log.is_file()
            and nf_log not in already_deleted
            and not _is_within(nf_log, already_deleted)
        ):
            actions.append(("delete", nf_log))

    # 3. workdir root files
    for fname in _WORKDIR_FILES_TO_DELETE:
        fpath = workdir / fname
        if fpath.exists():
            actions.append(("delete", fpath))

    return actions


def run_cleanup(dry_run: bool = True, include_cleaned: bool = False) -> None:
    reg = RegistryManager()
    done = reg.done_tickets(limit=None, include_cleaned=include_cleaned)

    if not done:
        console.print("[yellow]No done tickets found in registry.[/yellow]")
        return

    table = Table(title="Cleanup plan", show_header=True, header_style="bold cyan")
    table.add_column("Action")
    table.add_column("Ticket")
    table.add_column("ToL ID")
    table.add_column("Path")
    table.add_column("Size", justify="right")

    all_targets: list[tuple[str, str, Path]] = []  # (ticket_id, kind, path)
    processed_ticket_ids: list[str] = []
    total_bytes = 0

    for ticket in done:
        ticket_id = ticket["ticket_id"]
        tol_id = ticket.get("tol_id", "")
        workdir = Path(ticket.get("workdir", ""))
        if not workdir.exists():
            log.debug("Workdir missing, skipping: %s", workdir)
            continue
        processed_ticket_ids.append(ticket_id)
        tracker = RunTracker(workdir)
        targets = plan_cleanup(workdir, tol_id, tracker)
        for kind, t in targets:
            num_bytes = _size_bytes(t)
            table.add_row(kind, ticket_id, tol_id, shorten_path(t, workdir), _fmt_size(num_bytes))
            all_targets.append((ticket_id, kind, t))
            total_bytes += num_bytes or 0

    # Tickets already fully clean (no actions planned) never need rescanning again.
    already_clean_ticket_ids = {
        ticket_id
        for ticket_id in processed_ticket_ids
        if not any(tid == ticket_id for tid, _, _ in all_targets)
    }

    if not all_targets:
        console.print("[green]Nothing to clean up.[/green]")
        if not dry_run:
            for ticket_id in already_clean_ticket_ids:
                reg.mark_cleaned_up(ticket_id)
        return

    table.add_row("", "", "", "[bold]Total[/bold]", f"[bold]{total_bytes / 1024**3:.2f} GB[/bold]")
    console.print(table)

    if dry_run:
        console.print(
            f"\n[yellow]Dry run — {len(all_targets)} item(s) listed above would be applied. "
            "Pass [bold]--yes[/bold] to execute.[/yellow]"
        )
        return

    removed = 0
    gzip_submitted = 0
    errors = 0
    gzip_by_dir: dict[Path, list[Path]] = {}
    for _, kind, path in all_targets:
        if kind == "gzip":
            gzip_by_dir.setdefault(path.parent, []).append(path)
    ticket_error_counts: dict[str, int] = dict.fromkeys(processed_ticket_ids, 0)

    for ticket_id, kind, path in all_targets:
        if kind == "delete":
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                log.info("Deleted: %s", path)
                removed += 1
            except OSError as exc:
                log.warning("Could not delete %s: %s", path, exc)
                errors += 1
                ticket_error_counts[ticket_id] += 1
        elif kind == "truncate":
            try:
                path.write_bytes(b"")
                log.info("Truncated: %s", path)
                removed += 1
            except OSError as exc:
                log.warning("Could not truncate %s: %s", path, exc)
                errors += 1
                ticket_error_counts[ticket_id] += 1
        elif kind == "gzip":
            parent = path.parent
            files = gzip_by_dir.pop(parent, None)
            if files is None:
                continue
            names = " ".join(shlex.quote(f.name) for f in files)
            inner_cmd = f"cd {shlex.quote(str(parent))} && pigz -p 8 {names}"
            bsub_opts = build_bsub_opts(
                memory_mb=4000,
                cores=8,
                queue="normal",
                output="gzip_fa.out",
                error="gzip_fa.err",
                run_dir=parent,
            )
            try:
                job_id = _submit_bsub(inner_cmd, bsub_opts, dry_run)
            except BsubSubmissionError as exc:
                log.warning("Failed to submit gzip job for %s: %s", parent, exc)
                errors += 1
                ticket_error_counts[ticket_id] += 1
                continue
            log.info("Submitted gzip job %s for %s", job_id, parent)
            gzip_submitted += 1
        else:  # pragma: no cover - defensive
            log.warning("Unknown cleanup action kind %r for %s", kind, path)

    for ticket_id in already_clean_ticket_ids:
        reg.mark_cleaned_up(ticket_id)
    for ticket_id, error_count in ticket_error_counts.items():
        if error_count == 0 and ticket_id not in already_clean_ticket_ids:
            reg.mark_cleaned_up(ticket_id)

    console.print(
        f"\n[green]Removed/truncated {removed} item(s).[/green]"
        + (f" [cyan]{gzip_submitted} gzip job(s) submitted.[/cyan]" if gzip_submitted else "")
        + (f" [red]{errors} error(s).[/red]" if errors else "")
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@click.command("cleanup")
@click.option(
    "--yes",
    is_flag=True,
    default=False,
    help="Actually delete files (default: dry run, just show what would be removed).",
)
@click.option(
    "--include-cleaned",
    is_flag=True,
    default=False,
    help="Also rescan done tickets already marked cleaned_up (ignores the skip).",
)
@click.pass_context
def cleanup_cmd(ctx, yes, include_cleaned):
    """Free disk space for done tickets.

    For each workdir of tickets already marked as done:

    - Deletes older run dirs for every step in _STEPS_KEEP_LATEST (pretext_to_asm,
      hic_remapping, hic_remapping_hap{N}, rename_and_orient[_hap2], fastga,
      find_reference, qv, busco_curated, busco_synteny, microchromosome_second_shot,
      microchromosome_combine, pretext_to_asm_recurate[_hap2], blast_contaminants),
      keeping only the latest successful run per step (else the last run dir on
      disk that is not untracked or still started) — the dir canonical
      resolution reads.
    - Deletes Nextflow scratch (work/, .nextflow/, .nextflow.log*), both inside
      kept run dirs and anywhere else under the workdir.
    - Deletes original.fa from the workdir root.
    - Deletes FastK .ktab/.post per-thread index files and FastGA .bps/.gix/.1gdb
      db files found inside any kept run dir.
    - In find_reference's kept run dir: truncates the used *_reheader.fna to
      0 bytes (filename kept, so which reference was used stays visible)
      instead of deleting it, and deletes the raw downloaded reference.
    - In busco_curated / busco_synteny kept run dirs: deletes busco_downloads/,
      BUSCO's logs/ and the per-gene run_*/ subdirs (hmmer_output,
      miniprot_output, busco_sequences), also under busco_out/, keeping the
      short summaries and full_table.tsv.
    - In fastga's kept run dir: deletes *_add_NM.paf, *_add_NM.delta, *.1aln, tmp/ and
      tmp2/; DotPrep's .coords/.coords.idx/uniqueAnchorFiltered .delta.gz stay.
    - Gzips in place, via one fire-and-forget bsub pigz job per run dir, the
      non-empty curated .fa files in pretext_to_asm's kept run dir and the
      *FastGA.paf in fastga's (gunzip it before re-running fastga-stats on a
      reopened ticket).

    Skips done tickets already marked cleaned_up from a prior successful run
    (reopening a ticket clears the mark);
    pass --include-cleaned to rescan them too.

    Runs as dry run by default — pass --yes to execute.
    """
    if getattr(ctx.obj, "dry_run", False):
        raise click.UsageError("--dry-run is not supported for 'cleanup'.")

    run_cleanup(dry_run=not yes, include_cleaned=include_cleaned)
