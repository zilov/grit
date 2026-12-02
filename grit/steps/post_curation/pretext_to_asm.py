"""Step: convert curated AGP + original.fa into a curated FASTA via pretext-to-asm."""

from __future__ import annotations

import glob
import logging
from pathlib import Path
from typing import Callable, Sequence

import rich_click as click

from grit.core.base_command import GritCommand
from grit.core.context import CurationContext
from grit.utils.helpers import (
    _HAP_TOKEN,
    _run,
    collect_outputs,
    inputs_newer_than_curated_fa,
    is_single_hap,
    parse_agp_tags,
    write_fake_outputs,
)
from grit.utils.modules import module_cmd
from grit.utils.output import print_done, print_step_header

log = logging.getLogger(__name__)

_OUTPUT_SPECS: list[tuple[str, str, list]] = [
    ("hap1_fa", "{tol_id}.{hap1}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
    ("hap2_fa", "{tol_id}.{hap2}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
    ("hap1_haplotigs", "{tol_id}.{hap1}.*.all_haplotigs.curated.fa", []),
    ("hap2_haplotigs", "{tol_id}.{hap2}.*.all_haplotigs.curated.fa", []),
    ("hap1_chr_list", "{tol_id}.{hap1}.*.chromosome.list.csv", []),
    ("hap2_chr_list", "{tol_id}.{hap2}.*.chromosome.list.csv", []),
    # one key per HAPn tag (N >= 3) painted in PretextView: hap3_fa, hap3_haplotigs, …
    ("hapN_fa", "{tol_id}.{hapN}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
    ("hapN_haplotigs", "{tol_id}.{hapN}.*.all_haplotigs.curated.fa", []),
    ("hapN_chr_list", "{tol_id}.{hapN}.*.chromosome.list.csv", []),
    # fallback: primary assembly naming (tried only if the hap1_* spec above didn't match —
    # a primary assembly has no {hap1}/"primary" token before these suffixes)
    (
        "hap1_fa",
        "{tol_id}.*.primary.curated.fa",
        [_HAP_TOKEN, "all_haplotigs", "additional_haplotigs"],
    ),
    ("hap1_haplotigs", "{tol_id}.*.all_haplotigs.curated.fa", [_HAP_TOKEN]),
    ("hap1_chr_list", "{tol_id}.*.primary.chromosome.list.csv", [_HAP_TOKEN]),
]


def _check_primary_tag(ctx: CurationContext, agp_path: Path) -> None:
    """Fail when a single-hap assembly curated in a combined map has no ``primary`` AGP tag."""
    if not (is_single_hap(ctx) and ctx.combine_for_curation):
        return
    tags = parse_agp_tags(agp_path)
    if any("primary" in tag for tag_set in tags.values() for tag in tag_set):
        return
    raise click.ClickException(
        f"No 'primary' tag found in {agp_path}.\n"
        f"This is a {ctx.hap1_prefix} assembly curated in a combined map, so the primary "
        "scaffolds have to be tagged as 'primary' in PretextView — without the tag "
        "pretext-to-asm cannot tell the primary assembly apart from what was merged into "
        "the map, and would write a wrong or empty primary FASTA.\n"
        "Tag the primary scaffolds in PretextView, re-export the AGP, copy it over and re-run."
    )


# ---------------------------------------------------------------------------
# Public step functions
# ---------------------------------------------------------------------------


def _run_pretext_to_asm_core(
    ctx: CurationContext,
    step_name: str,
    original_fa: Path,
    original_fa_missing_msg: str,
    agp_search_dir: Path,
    out_fa_name: str,
    output_specs: list[tuple[str, str, list[str]]],
    *,
    agp_glob: str | None = None,
    output_transform: Callable[[Path], None] | None = None,
    agp_validators: Sequence[Callable[[Path], None]] = (),
    required_output: str | None = None,
) -> Path:
    """
    Runs pretext-to-asm for one (original_fa, agp) pair under a tracked step.

    Looks for *agp_glob* (default ``{tol_id}*.agp*``) in *agp_search_dir*, runs
    pretext-to-asm, optionally calls *output_transform(run_dir)* to let the
    caller write extra files into run_dir before outputs are collected, and
    records outputs via *output_specs* under *step_name*. Each callable in
    *agp_validators* (plus the always-applied ``primary`` tag check) is handed the
    resolved AGP before anything is run, and may fail the step. A
    *required_output* key missing from the collected outputs fails the run
    instead of recording success. Returns the run_dir
    (which may be a prior run's dir if the step was skipped as already done).

    Shared by ``run_pretext_to_asm`` (main assembly), ``run_microchromosome_combine``
    (micro-assembly small chromosomes), and ``run_pretext_to_asm_recurate``
    (re-curation of an already-remapped map).
    """
    # Check for existing successful run; re-run if AGP or original.fa is newer than curated FASTA
    if not ctx.print_only and ctx.tracker:
        prev_dir = ctx.tracker.latest_run_dir(step_name)
        if prev_dir and list(prev_dir.glob(f"{ctx.tol_id}*.curated.fa")):
            if inputs_newer_than_curated_fa(
                agp_search_dir,
                ctx.tol_id,
                prev_dir,
                extra_inputs=[original_fa],
                agp_glob=agp_glob,
            ):
                log.info(
                    "AGP or original.fa is newer than curated FASTA — re-running %s", step_name
                )
            else:
                log.info("Curated FASTA already exists — skipping: %s", prev_dir)
                print_done(f"Already done → {prev_dir}")
                return prev_dir

    # Start tracking
    run_dir = (
        ctx.tracker.start(step_name, ctx.ticket_id, ctx.tol_id, untracked=ctx.untracked)
        if ctx.tracker
        else ctx.workdir / step_name / "untracked"
    )
    out_fa = run_dir / out_fa_name

    if not ctx.print_only and not original_fa.exists():
        if ctx.tracker:
            ctx.tracker.finish(step_name, run_dir, "failed", untracked=ctx.untracked)
        raise FileNotFoundError(original_fa_missing_msg)

    # AGP is uploaded by the user to agp_search_dir
    agp_pattern = str(agp_search_dir / (agp_glob or f"{ctx.tol_id}*.agp*"))
    if ctx.print_only:
        agp_path = agp_pattern
        log.info("AGP (pattern): %s", agp_path)
        log.info("Output → %s", out_fa)
    else:
        agp_files = sorted(glob.glob(agp_pattern))
        if not agp_files:
            if ctx.tracker:
                ctx.tracker.finish(step_name, run_dir, "failed", untracked=ctx.untracked)
            raise FileNotFoundError(
                f"No AGP file found at {agp_pattern}. Copy AGP from local machine first.\n"
                f"  scp ~/curations/work/{ctx.tol_id}/{ctx.tol_id}*.agp* "
                f"{ctx.farm_host}:{agp_search_dir}/"
            )
        if len(agp_files) > 1:
            # Picking one arbitrarily silently curates against the wrong AGP.
            if ctx.tracker:
                ctx.tracker.finish(step_name, run_dir, "failed", untracked=ctx.untracked)
            listed = "\n".join(f"  {f}" for f in agp_files)
            raise FileNotFoundError(
                f"{len(agp_files)} AGP files match {agp_pattern} — "
                f"can't tell which one to curate against:\n{listed}\n"
                f"Remove the ones you don't want, leaving exactly one."
            )
        agp_path = agp_files[0]
        log.info("AGP: %s", agp_path)
        try:
            _check_primary_tag(ctx, Path(agp_path))
            for validate in agp_validators:
                validate(Path(agp_path))
        except Exception:
            if ctx.tracker:
                ctx.tracker.finish(step_name, run_dir, "failed", untracked=ctx.untracked)
            raise

    cmd = (
        f"{module_cmd('PRETEXT_TO_ASM')} && pretext-to-asm"
        f" -a {original_fa}"
        f" -p {agp_path}"
        f" -o {out_fa}"
    )
    try:
        _run(cmd, ctx.print_only, capture=False)
        if output_transform and not ctx.print_only:
            output_transform(run_dir)
        if ctx.tracker:
            outputs = collect_outputs(
                output_specs, run_dir, ctx.tol_id, hap1=ctx.hap1_prefix, hap2=ctx.hap2_prefix
            )
            if required_output and required_output not in outputs and not ctx.print_only:
                raise FileNotFoundError(
                    f"{step_name} produced no curated FASTA ({required_output!r}) in {run_dir} "
                    "— canonical file resolution would silently fall back to older output."
                )
            ctx.tracker.finish(
                step_name, run_dir, "success", outputs=outputs or None, untracked=ctx.untracked
            )
    except Exception:
        if ctx.tracker:
            ctx.tracker.finish(step_name, run_dir, "failed", untracked=ctx.untracked)
        raise

    print_done(f"Curated FASTA → {out_fa}")
    return run_dir


def _dry_run_chr_list(ctx: CurationContext) -> bytes:
    """Build a chromosome list from the sandbox AGP's SUPERs; a painted tag names the chromosome."""
    agps = sorted(ctx.workdir.glob(f"{ctx.tol_id}*.agp*"), key=lambda p: p.stat().st_mtime)
    rows: dict[str, str] = {}
    for line in agps[-1].read_text().splitlines() if agps else []:
        parts = line.split("\t")
        if parts[0].startswith("SUPER_") and parts[0] not in rows:
            tag = parts[10] if len(parts) > 10 else parts[0].removeprefix("SUPER_")
            rows[parts[0]] = f"SUPER_{tag},{tag},yes\n"
    return "".join(rows.values()).encode() or b"SUPER_1,1,yes\n"


def run_pretext_to_asm(ctx: CurationContext) -> None:
    """
    Converts the curated AGP + original.fa into a curated FASTA via pretext-to-asm.

    Output FASTA goes into a timestamped run directory:
    ``{workdir}/pretext_to_asm/<timestamp>/{tol_id}.{release_version}.fa``

    Notebook source: ``pre_and_post_curation()`` — ``generate_fasta_from_agp`` section.

    Steps:
        1. Verify ``{ctx.workdir}/original.fa`` exists (or warn in print_only mode).
        2. Verify ``{ctx.workdir}/{ctx.tol_id}*.agp*`` glob matches at least one file.
        3. Build and execute::

               module load grit && pretext-to-asm \
                   -a {workdir}/original.fa \
                   -p {agp_path} \
                   -o {run_dir}/{tol_id}.{release_version}.fa

    Prints:
        Step header, AGP path found, command executed.
    Next step hint: ``ensure_haplotig_files(ctx)``
    """
    log.info("pretext-to-asm | ticket=%s tol_id=%s", ctx.ticket_id, ctx.tol_id)
    print_step_header(ctx.ticket_id, ctx.tol_id, "Pretext to ASM")

    if ctx.dry_run:
        run_dir = ctx.tracker.start(
            "pretext_to_asm", ctx.ticket_id, ctx.tol_id, untracked=ctx.untracked
        )
        chr_list = _dry_run_chr_list(ctx)
        outputs = write_fake_outputs(
            "pretext_to_asm",
            run_dir,
            ctx.tol_id,
            hap1=ctx.hap1_prefix,
            hap2=ctx.hap2_prefix,
            content={
                "hap1_fa": b">SCAFFOLD_1\nACGTACGTACGT\n>SCAFFOLD_2\nACGTACGTACGT\n",
                "hap2_fa": b">HAP_SCAFFOLD_1\nACGTACGTACGT\n",
                "hap1_chr_list": chr_list,
                "hap2_chr_list": chr_list,
            },
        )
        (run_dir / f"{ctx.tol_id_versioned}.log").write_text(
            "Curation made 2 cuts in contigs, 5 breaks at gaps and 14 joins\n"
        )
        if is_single_hap(ctx):
            # write_fake_outputs writes every _OUTPUT_SPECS entry regardless of
            # assembly_type; drop the hap2 keys AND delete the files themselves,
            # so a single-hap dry-run's tracked outputs and on-disk state both
            # match what a real run would actually produce — a leftover file
            # here would still be findable by any glob-based (not tracker-based)
            # hap2 detection downstream.
            for key in ("hap2_fa", "hap2_haplotigs", "hap2_chr_list"):
                path = outputs.pop(key, None)
                if path:
                    Path(path).unlink(missing_ok=True)
        ctx.tracker.finish(
            "pretext_to_asm", run_dir, "success", outputs=outputs, untracked=ctx.untracked
        )
        print_done(f"[dry-run] Curated FASTA → {outputs.get('hap1_fa', run_dir)}")
        return

    original_fa = ctx.workdir / "original.fa"
    _run_pretext_to_asm_core(
        ctx,
        "pretext_to_asm",
        original_fa,
        f"original.fa not found at {original_fa}. Run setup_curation first.",
        ctx.workdir,
        f"{ctx.tol_id_versioned}.fa",
        _OUTPUT_SPECS,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@click.command("pretext-to-asm", cls=GritCommand)
@click.pass_context
def pretext_to_asm_cmd(ctx):
    """Convert curated AGP + original.fa into curated FASTA via pretext-to-asm."""
    from grit.core.click_cli import build_context

    curation_ctx = build_context(ctx.obj)
    try:
        run_pretext_to_asm(curation_ctx)
    except Exception:
        log.exception("pretext-to-asm failed")
        raise SystemExit(1)
