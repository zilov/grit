"""Step: re-run pretext-to-asm on a curated remapped Hi-C map ("curation of curated map")."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import rich_click as click

from grit.core.base_command import GritCommand
from grit.core.context import CurationContext
from grit.steps.post_curation.pretext_to_asm import _run_pretext_to_asm_core
from grit.utils.helpers import (
    find_canonical_fa,
    find_canonical_haplotigs,
    iter_agp_rows,
    refuse_hap2_on_single_hap,
)
from grit.utils.output import print_done, print_step_header, print_tip

log = logging.getLogger(__name__)

_RECURATE_TIP = (
    "This uses the current canonical FASTA as input.\n"
    "To remove this recurate output from the canonical pool: "
    "grit untrack -t {ticket} -r <ID of its {step_name} row in `grit status -t {ticket}`>"
)

_NEW_HAPLOTIGS_GLOBS = (
    "*.additional_haplotigs.curated.fa",
    "*.all_haplotigs.curated.fa",
    "*.haplotigs.fa",
)


def _merged_haplotigs_name(ctx: CurationContext, hap_prefix: str) -> str:
    """Filename for the merged (prior + new) haplotig FASTA of one haplotype."""
    return f"{ctx.tol_id}.{hap_prefix}.{ctx.release_version}.all_haplotigs.curated.fa"


def _output_specs_for_hap(
    ctx: CurationContext, hap_prefix: str
) -> list[tuple[str, str, list[str]]]:
    return [
        # hap-qualified naming first; the primary/unprefixed pattern below is only
        # tried if this found nothing (collect_outputs dedups by key).
        (
            f"{hap_prefix}_fa",
            f"{{tol_id}}.{hap_prefix}.*.curated.fa",
            ["all_haplotigs", "additional_haplotigs"],
        ),
        (
            f"{hap_prefix}_fa",
            "{tol_id}.*.primary.curated.fa",
            ["hap1", "hap2", "all_haplotigs", "additional_haplotigs"],
        ),
        (f"{hap_prefix}_chr_list", "{tol_id}.*.primary.chromosome.list.csv", []),
        (f"{hap_prefix}_haplotigs", _merged_haplotigs_name(ctx, hap_prefix), []),
    ]


def _merge_haplotigs_transform(merged_name: str, prior_haplotigs: Path | None):
    """Build the output_transform hook that merges haplotigs before collect_outputs runs."""

    def _transform(run_dir: Path) -> None:
        new_matches: list[Path] = []
        for pattern in _NEW_HAPLOTIGS_GLOBS:
            new_matches = sorted(run_dir.glob(pattern))
            if new_matches:
                break
        new_haplotigs = new_matches[-1] if new_matches else None

        prior_nonempty = bool(
            prior_haplotigs and prior_haplotigs.exists() and prior_haplotigs.stat().st_size > 0
        )
        new_nonempty = bool(
            new_haplotigs and new_haplotigs.exists() and new_haplotigs.stat().st_size > 0
        )

        if not prior_nonempty and not new_nonempty:
            return  # nothing to track

        merged_path = run_dir / merged_name
        if prior_nonempty and new_nonempty:
            merged_path.write_text(prior_haplotigs.read_text() + new_haplotigs.read_text())
        elif prior_nonempty:
            merged_path.write_text(prior_haplotigs.read_text())
        else:
            merged_path.write_text(new_haplotigs.read_text())

    return _transform


def _write_fake_recurate_outputs(
    ctx: CurationContext, run_dir: Path, hap_prefix: str
) -> dict[str, str]:
    """Write one placeholder file per hap-specific output spec, returning {key: path}."""
    outputs: dict[str, str] = {}
    for key, pattern, _excludes in _output_specs_for_hap(ctx, hap_prefix):
        if key in outputs:  # already written via earlier spec (fallback skip)
            continue
        rel_path = pattern.format(tol_id=ctx.tol_id).replace("*", "1").replace("?", "1")
        file_path = run_dir / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(b">fake\nACGT\n")
        outputs[key] = str(file_path)
    return outputs


def _check_unloc_tags(agp_path: Path) -> None:
    """Confirm (y/N) unloc-named scaffolds with no ``unloc`` tag in the AGP; fail without a tty."""
    rows = iter_agp_rows(agp_path)
    # A recurate map is built from the curated FASTA, so a previous round's unloc
    # name arrives either as the AGP object (PretextView kept the curated names) or
    # as the component of a re-named object — tagging is per row, so an object
    # counts as tagged when any of its rows carries the tag.
    object_tags: dict[str, set[str]] = {}
    for name, _component, tags in rows:
        object_tags.setdefault(name, set()).update(tags)

    untagged = {
        name
        for name, tags in object_tags.items()
        if "unloc" in name.lower() and not any("unloc" in tag for tag in tags)
    }
    untagged |= {
        component
        for _name, component, tags in rows
        if "unloc" in component.lower() and not any("unloc" in tag for tag in tags)
    }
    if not untagged:
        return
    listed = "\n".join(f"  {name}" for name in sorted(untagged))
    message = (
        f"These scaffolds in {agp_path} are named as unlocs but carry no 'unloc' tag:\n"
        f"{listed}\n"
        "Unlocs carried over from the previous curation round keep their names but lose "
        "their tag, so the recurated assembly would promote them to normal scaffolds.\n"
    )
    retag = "Re-tag them as unlocs in PretextView, re-export the AGP, copy it over and re-run."
    if not sys.stdin.isatty():
        raise click.ClickException(message + retag)
    # placing an unloc into its chromosome from the remapped map is a real curation choice
    log.warning(message)
    if not click.confirm("Were these unlocs placed into chromosomes on purpose?", default=False):
        raise click.ClickException(retag)


def run_pretext_to_asm_recurate(ctx: CurationContext, hap_prefix: str, step_name: str) -> Path:
    """
    Re-runs pretext-to-asm for one haplotype using the current canonical FASTA
    as input and a hap-qualified AGP from ``{workdir}/recurate/``.

    Merges haplotigs with whatever was canonical for this haplotype before
    this run (plain FASTA concatenation) — see ``_merge_haplotigs_transform``.

    Tracked under *step_name* (``pretext_to_asm_recurate`` for hap1,
    ``pretext_to_asm_recurate_hap2`` for hap2) so each haplotype's recuration
    status is fully independent.
    """
    if hap_prefix == ctx.hap2_prefix:
        refuse_hap2_on_single_hap(ctx)
    log.info(
        "pretext-to-asm-recurate | ticket=%s tol_id=%s hap=%s",
        ctx.ticket_id,
        ctx.tol_id,
        hap_prefix,
    )
    print_step_header(ctx.ticket_id, ctx.tol_id, f"Pretext to ASM recurate ({hap_prefix})")
    print_tip(_RECURATE_TIP.format(step_name=step_name, ticket=ctx.ticket_id))

    if ctx.dry_run:
        run_dir = ctx.tracker.start(step_name, ctx.ticket_id, ctx.tol_id, untracked=ctx.untracked)
        outputs = _write_fake_recurate_outputs(ctx, run_dir, hap_prefix)
        ctx.tracker.finish(step_name, run_dir, "success", outputs=outputs, untracked=ctx.untracked)
        dest = outputs.get(f"{hap_prefix}_fa", run_dir)
        print_done(f"[dry-run] Curated FASTA ({hap_prefix}) → {dest}")
        return run_dir

    prior_haplotigs: Path | None = None
    try:
        prior_haplotigs = find_canonical_haplotigs(ctx, hap_prefix)
    except FileNotFoundError:
        prior_haplotigs = None

    original_fa = find_canonical_fa(ctx, hap_prefix)
    agp_search_dir = ctx.recurate_dir
    if not ctx.print_only:
        agp_search_dir.mkdir(parents=True, exist_ok=True)
    print_tip(
        "Expected AGP location and naming for this step:\n"
        f"[bold cyan]{agp_search_dir}/{ctx.tol_id}.{hap_prefix}.recurate.agp[/bold cyan]\n"
        f"(any filename matching {ctx.tol_id}*{hap_prefix}*.agp* works)"
    )

    merged_name = _merged_haplotigs_name(ctx, hap_prefix)
    missing_fa_msg = (
        f"pretext-to-asm-recurate produced no curated FASTA for {hap_prefix!r}. "
        f"Expected {ctx.tol_id}.{hap_prefix}.*.curated.fa or "
        f"{ctx.tol_id}.*.primary.curated.fa — canonical file resolution would "
        "silently fall back to pre-recuration output."
    )
    run_dir = _run_pretext_to_asm_core(
        ctx,
        step_name,
        original_fa,
        f"No canonical FASTA found for {hap_prefix!r}. Run pretext-to-asm first.",
        agp_search_dir,
        f"{ctx.tol_id_versioned}.fa",
        _output_specs_for_hap(ctx, hap_prefix),
        agp_glob=f"{ctx.tol_id}*{hap_prefix}*.agp*",
        output_transform=_merge_haplotigs_transform(merged_name, prior_haplotigs),
        agp_validators=(_check_unloc_tags,),
        # without it canonical resolution silently stays on pre-recuration data
        required_output=f"{hap_prefix}_fa",
    )

    # a skipped "already done" run was never checked by the core
    if not ctx.print_only and ctx.tracker:
        if not ctx.tracker.get_output(step_name, f"{hap_prefix}_fa"):
            raise FileNotFoundError(f"{missing_fa_msg} (run dir: {run_dir})")

    return run_dir


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@click.command("pretext-to-asm-recurate", cls=GritCommand)
@click.option(
    "--hap2",
    "run_hap2",
    is_flag=True,
    default=False,
    help="Recurate hap2 instead of hap1.",
)
@click.pass_context
def pretext_to_asm_recurate_cmd(ctx, run_hap2):
    """Re-run pretext-to-asm on a curated remapped Hi-C map."""
    from grit.core.click_cli import build_context

    curation_ctx = build_context(ctx.obj)
    hap_prefix = curation_ctx.hap2_prefix if run_hap2 else curation_ctx.hap1_prefix
    step_name = "pretext_to_asm_recurate_hap2" if run_hap2 else "pretext_to_asm_recurate"
    try:
        run_pretext_to_asm_recurate(curation_ctx, hap_prefix, step_name)
    except Exception:
        log.exception("pretext-to-asm-recurate failed")
        raise SystemExit(1)
