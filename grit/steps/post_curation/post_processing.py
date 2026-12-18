"""Step: run post-processing pipeline (contamination screen + submission prep)."""

from __future__ import annotations

import logging
import subprocess

import rich_click as click

from grit.core.base_command import GritCommand
from grit.core.context import CurationContext
from grit.utils.helpers import curated_haps, is_single_hap, require_workdir
from grit.utils.output import console, print_done, print_step_header

log = logging.getLogger(__name__)

_POST_PROC_CONF = "/software/grit/projects/contamination_screen/conf/contamination_screen.conf"


def _refuse_chr_lists_against_jira(ctx: CurationContext) -> None:
    """Raise when Jira's chromosome list count disagrees with the non-empty curated lists."""
    if is_single_hap(ctx) or ctx.chromosome_list_files not in (1, 2):
        return
    v = ctx.release_version
    lists = {
        hap: ctx.assembly_curated_dir / f"{ctx.tol_id}.{hap}.{v}.primary.chromosome.list.csv"
        for hap in curated_haps(ctx)
    }
    if not all(p.exists() for p in lists.values()):
        return
    chrom = [hap for hap, p in lists.items() if p.stat().st_size > 0]
    if len(chrom) == ctx.chromosome_list_files:
        return
    state = "\n".join(
        f"  {hap}: {'chromosome' if hap in chrom else 'scaffold (empty list)'}" for hap in lists
    )
    raise click.UsageError(
        f"Jira 'Chromosome list files' is {ctx.chromosome_list_files}, but {len(chrom)} "
        f"curated chromosome lists are non-empty:\n{state}\n"
        "To publish a haplotype at scaffold level, empty its list:\n"
        + "".join(f"  truncate -s 0 {lists[hap]}\n" for hap in chrom[1:])
        + "To publish haplotype N at chromosome level, refill its list:\n"
        f"  grit finalize-qc -t {ctx.ticket_id} --hap-level N=chromosome\n"
        "or correct 'Chromosome list files' in Jira."
    )


# ---------------------------------------------------------------------------
# Public step functions
# ---------------------------------------------------------------------------


def run_post_processing(ctx: CurationContext) -> None:
    """
    Runs the post-processing Snakemake pipeline for the curated assembly.

    Sources the contamination screen config, changes into the curated assembly
    directory, and runs ``post_process_rc {ticket_id}``.

    Streams stdout/stderr directly to the terminal.
    """
    log.info("post-processing | ticket=%s tol_id=%s", ctx.ticket_id, ctx.tol_id)
    print_step_header(ctx.ticket_id, ctx.tol_id, "Post-processing")

    require_workdir(ctx)
    if ctx.forked_from:
        raise click.UsageError(
            f"{ctx.ticket_id} is a fork of {ctx.forked_from}'s ticket; only they can run pp."
        )
    _refuse_chr_lists_against_jira(ctx)

    run_dir = (
        ctx.tracker.start("post_processing", ctx.ticket_id, ctx.tol_id, untracked=ctx.untracked)
        if ctx.tracker
        else None
    )

    if ctx.dry_run:
        if ctx.tracker and run_dir:
            ctx.tracker.finish("post_processing", run_dir, "success", untracked=ctx.untracked)
        print_done("[dry-run] Post-processing complete.")
        return

    script_lines = [
        f"source {_POST_PROC_CONF}",
        "shopt -s expand_aliases",
        f"cd {ctx.assembly_curated_dir}",
        f"post_process_rc {ctx.ticket_id}",
    ]
    console.print("\n[yellow]Commands:[/yellow]")
    for line in script_lines:
        console.print(f"  [green]{line}[/green]")

    if not ctx.print_only:
        script = "\n".join(script_lines)
        try:
            subprocess.run(["bash"], input=script, text=True, check=True)
            if ctx.tracker and run_dir:
                ctx.tracker.finish("post_processing", run_dir, "success", untracked=ctx.untracked)
            from grit.core.registry import RegistryManager

            if not ctx.foreign:  # the owner's next `grit status` marks theirs done
                RegistryManager().mark_done(ctx.ticket_id)
        except subprocess.CalledProcessError:
            if ctx.tracker and run_dir:
                ctx.tracker.finish("post_processing", run_dir, "failed", untracked=ctx.untracked)
            raise

    print_done("Post-processing complete.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@click.command("post-processing", cls=GritCommand)
@click.pass_context
def post_processing_cmd(ctx):
    """Run post-processing pipeline (contamination screen + submission prep)."""
    from grit.core.click_cli import build_context

    curation_ctx = build_context(ctx.obj, refresh_jira=True)
    try:
        run_post_processing(curation_ctx)
    except click.UsageError:
        raise
    except Exception:
        log.exception("post-processing failed")
        raise SystemExit(1)


@click.command("pp", cls=GritCommand)
@click.pass_context
def pp_cmd(ctx):
    """Alias for post-processing."""
    from grit.core.click_cli import build_context

    curation_ctx = build_context(ctx.obj, refresh_jira=True)
    try:
        run_post_processing(curation_ctx)
    except click.UsageError:
        raise
    except Exception:
        log.exception("post-processing failed")
        raise SystemExit(1)
