"""Tests for post_curation steps."""

import shlex
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from grit.steps.post_curation import (
    finalize_for_qc,
    run_haplotig_files,
    run_hic_remapping,
    run_pretext_to_asm,
    run_qv,
)
from tests.conftest import seed_step

# ---------------------------------------------------------------------------
# collect_outputs
# ---------------------------------------------------------------------------


def test_collect_outputs_basic(tmp_path):
    """collect_outputs globs for files and returns {key: path_str} dict."""
    from grit.utils.helpers import collect_outputs

    tol_id = "xbTest1"
    fa = tmp_path / f"{tol_id}.hap1.1.curated.fa"
    fa.write_text("")

    specs = [
        ("hap1_fa", "{tol_id}.{hap1}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
    ]
    result = collect_outputs(specs, tmp_path, tol_id, hap1="hap1", hap2="hap2")
    assert result == {"hap1_fa": str(fa)}


def test_collect_outputs_excludes(tmp_path):
    """collect_outputs skips files that contain an exclude keyword."""
    from grit.utils.helpers import collect_outputs

    tol_id = "xbTest1"
    haplo = tmp_path / f"{tol_id}.hap1.1.all_haplotigs.curated.fa"
    haplo.write_text("")

    specs = [
        ("hap1_fa", "{tol_id}.{hap1}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
    ]
    result = collect_outputs(specs, tmp_path, tol_id, hap1="hap1", hap2="hap2")
    assert result == {}


def test_collect_outputs_fallback(tmp_path):
    """collect_outputs falls back to later spec when earlier key not matched."""
    from grit.utils.helpers import collect_outputs

    tol_id = "xbTest1"
    primary = tmp_path / f"{tol_id}.1.primary.curated.fa"
    primary.write_text("")

    specs = [
        ("hap1_fa", "{tol_id}.{hap1}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
        (
            "hap1_fa",
            "{tol_id}.*.primary.curated.fa",
            ["hap1", "hap2", "all_haplotigs", "additional_haplotigs"],
        ),
    ]
    result = collect_outputs(specs, tmp_path, tol_id, hap1="hap1", hap2="hap2")
    assert result == {"hap1_fa": str(primary)}


def test_collect_outputs_fallback_skipped_when_already_found(tmp_path):
    """collect_outputs skips later specs for a key already found."""
    from grit.utils.helpers import collect_outputs

    tol_id = "xbTest1"
    hap1_fa = tmp_path / f"{tol_id}.hap1.1.curated.fa"
    hap1_fa.write_text("")
    primary = tmp_path / f"{tol_id}.1.primary.curated.fa"
    primary.write_text("")

    specs = [
        ("hap1_fa", "{tol_id}.{hap1}.*.curated.fa", ["all_haplotigs", "additional_haplotigs"]),
        (
            "hap1_fa",
            "{tol_id}.*.primary.curated.fa",
            ["hap1", "hap2", "all_haplotigs", "additional_haplotigs"],
        ),
    ]
    result = collect_outputs(specs, tmp_path, tol_id, hap1="hap1", hap2="hap2")
    assert result == {"hap1_fa": str(hap1_fa)}


def test_output_specs_resolve_haplotigs_and_chr_list_for_primary_assembly(tmp_path):
    """A primary assembly's pretext-to-asm output filenames don't carry a
    {hap1} token before "all_haplotigs"/"chromosome.list" (unlike hap1/hap2
    assemblies) — the fallback specs must still populate hap1_haplotigs and
    hap1_chr_list, or `grit status`'s Canonical column silently omits them."""
    from grit.steps.post_curation.pretext_to_asm import _OUTPUT_SPECS
    from grit.utils.helpers import collect_outputs

    tol_id = "nxAngMala2"
    fa = tmp_path / f"{tol_id}.1.primary.curated.fa"
    fa.write_text("")
    haplotigs = tmp_path / f"{tol_id}.1.all_haplotigs.curated.fa"
    haplotigs.write_text("")
    chr_list = tmp_path / f"{tol_id}.1.primary.chromosome.list.csv"
    chr_list.write_text("")

    result = collect_outputs(_OUTPUT_SPECS, tmp_path, tol_id, hap1="primary", hap2="alternate")

    assert result["hap1_fa"] == str(fa)
    assert result["hap1_haplotigs"] == str(haplotigs)
    assert result["hap1_chr_list"] == str(chr_list)


# ---------------------------------------------------------------------------
# run_pretext_to_asm
# ---------------------------------------------------------------------------


@patch("grit.steps.post_curation.pretext_to_asm._run")
@patch("grit.steps.post_curation.pretext_to_asm.glob.glob")
def test_run_pretext_to_asm_builds_correct_command(mock_glob, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 2

    # create original.fa so existence check passes
    (tmp_path / "original.fa").write_text("")

    agp = str(tmp_path / "sDipInt39.agp")
    mock_glob.return_value = [agp]
    mock_run.return_value = ""

    run_pretext_to_asm(mock_ctx)

    calls = [str(c) for c in mock_run.call_args_list]
    assert any("pretext-to-asm" in c for c in calls)
    assert any("original.fa" in c for c in calls)
    assert any(agp in c for c in calls)
    # pretext-to-asm takes the release version from the -o name (<tol>.<v>.fa)
    assert any("sDipInt39.2.fa" in c for c in calls)


@patch("grit.steps.post_curation.pretext_to_asm._run")
@patch("grit.steps.post_curation.pretext_to_asm.glob.glob", return_value=[])
def test_run_pretext_to_asm_raises_when_no_agp(mock_glob, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    (tmp_path / "original.fa").write_text("")

    with pytest.raises(FileNotFoundError, match="AGP file"):
        run_pretext_to_asm(mock_ctx)


def test_run_pretext_to_asm_raises_when_no_original_fa(mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    # original.fa does NOT exist

    with pytest.raises(FileNotFoundError, match="original.fa"):
        run_pretext_to_asm(mock_ctx)


@patch("grit.steps.post_curation.pretext_to_asm._run")
def test_run_pretext_to_asm_print_only_skips_checks(mock_run, mock_ctx, tmp_path):
    """In print_only mode no filesystem checks should occur."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.print_only = True
    mock_run.return_value = ""

    # Should not raise even though files don't exist
    run_pretext_to_asm(mock_ctx)


@patch("grit.steps.post_curation.pretext_to_asm._run")
@patch("grit.steps.post_curation.pretext_to_asm.glob.glob")
def test_run_pretext_to_asm_dry_run_writes_fake_fasta_with_scaffold_headers(
    mock_glob, mock_run, mock_ctx, tmp_path
):
    """Dry-run must skip real AGP/subprocess work and write a fake curated FASTA
    with SCAFFOLD_ headers, tracked under the real _OUTPUT_SPECS keys."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)

    run_pretext_to_asm(mock_ctx)

    mock_run.assert_not_called()
    mock_glob.assert_not_called()

    hap1_fa_path = mock_ctx.tracker.get_output("pretext_to_asm", "hap1_fa")
    assert hap1_fa_path is not None
    hap1_fa = Path(hap1_fa_path)
    assert hap1_fa.exists()
    content = hap1_fa.read_text()
    assert "SCAFFOLD_1" in content
    assert "SCAFFOLD_2" in content

    hap2_fa_path = mock_ctx.tracker.get_output("pretext_to_asm", "hap2_fa")
    assert hap2_fa_path is not None
    assert "HAP_SCAFFOLD_1" in Path(hap2_fa_path).read_text()


def test_run_pretext_to_asm_dry_run_single_hap_omits_hap2_outputs(mock_ctx_primary, tmp_path):
    """A primary/alternate (single-hap) ticket's dry-run must not fabricate hap2
    outputs — same class of bug already fixed once in blast_contaminants."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(
        mock_ctx_primary.ticket_id,
        mock_ctx_primary.tol_id,
        mock_ctx_primary.species,
        mock_ctx_primary.workdir,
    )
    mock_ctx_primary.tracker = RunTracker(tmp_path, registry=registry)

    run_pretext_to_asm(mock_ctx_primary)

    last_run = mock_ctx_primary.tracker.history("pretext_to_asm")[-1]
    tracked_outputs = last_run["outputs"]
    assert "hap1_fa" in tracked_outputs
    assert "hap2_fa" not in tracked_outputs
    assert "hap2_haplotigs" not in tracked_outputs
    assert "hap2_chr_list" not in tracked_outputs

    # Popping the tracker keys isn't enough — a leftover file would still be
    # findable by any glob-based (not tracker-based) hap2 detection downstream.
    run_dir = last_run["run_dir"]
    assert list(Path(run_dir).glob("*.hap2.*")) == []
    assert list(Path(run_dir).glob("*.alternate.*")) == []
    assert "hap2_chr_list" not in tracked_outputs


def test_run_pretext_to_asm_dry_run_output_resolves_via_find_canonical_fa(mock_ctx, tmp_path):
    """The fake FASTA written in dry-run mode must resolve through the real
    canonical-FASTA resolution pool, not just via tracker bookkeeping."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.utils.helpers import find_canonical_fa

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)

    run_pretext_to_asm(mock_ctx)

    expected = Path(mock_ctx.tracker.get_output("pretext_to_asm", "hap1_fa"))
    resolved = find_canonical_fa(mock_ctx, mock_ctx.hap1_prefix)
    assert resolved == expected


@patch("grit.steps.post_curation.pretext_to_asm._run")
@patch("grit.steps.post_curation.pretext_to_asm.glob.glob")
def test_run_pretext_to_asm_core_custom_agp_glob(mock_glob, mock_run, mock_ctx, tmp_path):
    """A custom agp_glob overrides the default {tol_id}*.agp* pattern."""
    from grit.steps.post_curation.pretext_to_asm import _run_pretext_to_asm_core

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    original_fa = tmp_path / "original.fa"
    original_fa.write_text("")
    agp = str(tmp_path / "sDipInt39.hap1.recurate.agp")
    mock_glob.return_value = [agp]
    mock_run.return_value = ""

    _run_pretext_to_asm_core(
        mock_ctx,
        "pretext_to_asm_recurate",
        original_fa,
        "missing",
        tmp_path,
        "sDipInt39.fa",
        [],
        agp_glob="sDipInt39*hap1*.agp*",
    )

    glob_pattern = mock_glob.call_args[0][0]
    assert glob_pattern == str(tmp_path / "sDipInt39*hap1*.agp*")


@patch("grit.steps.post_curation.pretext_to_asm._run")
@patch("grit.steps.post_curation.pretext_to_asm.glob.glob")
def test_run_pretext_to_asm_core_default_agp_glob_unchanged(
    mock_glob, mock_run, mock_ctx, tmp_path
):
    """Omitting agp_glob keeps today's {tol_id}*.agp* pattern (no regression)."""
    from grit.steps.post_curation.pretext_to_asm import _run_pretext_to_asm_core

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    original_fa = tmp_path / "original.fa"
    original_fa.write_text("")
    agp = str(tmp_path / "sDipInt39.agp")
    mock_glob.return_value = [agp]
    mock_run.return_value = ""

    _run_pretext_to_asm_core(
        mock_ctx, "pretext_to_asm", original_fa, "missing", tmp_path, "sDipInt39.fa", []
    )

    glob_pattern = mock_glob.call_args[0][0]
    assert glob_pattern == str(tmp_path / "sDipInt39*.agp*")


@patch("grit.steps.post_curation.pretext_to_asm._run")
@patch("grit.steps.post_curation.pretext_to_asm.glob.glob")
def test_run_pretext_to_asm_core_output_transform_runs_before_collect_outputs(
    mock_glob, mock_run, mock_ctx, tmp_path
):
    """output_transform can write a file that collect_outputs then picks up,
    all within the single finish() call collect_outputs feeds into."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.post_curation.pretext_to_asm import _run_pretext_to_asm_core

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)

    original_fa = tmp_path / "original.fa"
    original_fa.write_text("")
    agp = str(tmp_path / "sDipInt39.agp")
    mock_glob.return_value = [agp]
    mock_run.return_value = ""

    def _write_extra_file(run_dir):
        (run_dir / "hap1.extra_output.fa").write_text(">seq\nACGT\n")

    output_specs = [("hap1_extra", "hap1.extra_output.fa", [])]
    run_dir = _run_pretext_to_asm_core(
        mock_ctx,
        "pretext_to_asm",
        original_fa,
        "missing",
        tmp_path,
        "sDipInt39.fa",
        output_specs,
        output_transform=_write_extra_file,
    )

    assert mock_ctx.tracker.get_output("pretext_to_asm", "hap1_extra") == str(
        run_dir / "hap1.extra_output.fa"
    )


# ---------------------------------------------------------------------------
# run_haplotig_files
# ---------------------------------------------------------------------------


def test_run_haplotig_files_creates_empty_for_hap1(mock_ctx, tmp_path):
    """Dual-hap naming is driven by what pretext-to-asm actually produced on disk."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.assembly_type = "hap1"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.release_version = 1

    (tmp_path / "sDipInt39.hap1.1.primary.curated.fa").write_text(">seq\n")

    run_haplotig_files(mock_ctx)

    expected = tmp_path / "sDipInt39.hap1.1.all_haplotigs.curated.fa"
    assert expected.exists()
    assert expected.stat().st_size == 0


def test_run_haplotig_files_creates_empty_for_primary(mock_ctx_primary, tmp_path):
    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.tol_id = "ilHelSara1"
    mock_ctx_primary.assembly_type = "primary"
    mock_ctx_primary.release_version = 1

    (tmp_path / "ilHelSara1.1.primary.curated.fa").write_text(">seq\n")

    run_haplotig_files(mock_ctx_primary)

    expected = tmp_path / "ilHelSara1.1.all_haplotigs.curated.fa"
    assert expected.exists()


def test_run_haplotig_files_uses_disk_naming_over_yaml_when_mismatched(mock_ctx, tmp_path):
    """yaml declares primary/alternate but pretext-to-asm produced hap1/hap2 output —
    haplotig files must be named to match what's actually on disk, per-haplotype,
    not the single unprefixed name the YAML would suggest."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "ilScoBasi3"
    mock_ctx.assembly_type = "primary"
    mock_ctx.hap1_prefix = "primary"
    mock_ctx.hap2_prefix = "alternate"
    mock_ctx.release_version = 1

    (tmp_path / "ilScoBasi3.hap1.1.primary.curated.fa").write_text(">seq\n")
    (tmp_path / "ilScoBasi3.hap2.1.primary.curated.fa").write_text(">seq\n")

    run_haplotig_files(mock_ctx)

    assert (tmp_path / "ilScoBasi3.hap1.1.all_haplotigs.curated.fa").exists()
    assert (tmp_path / "ilScoBasi3.hap2.1.all_haplotigs.curated.fa").exists()
    assert not (tmp_path / "ilScoBasi3.1.all_haplotigs.curated.fa").exists()


def test_run_haplotig_files_nonempty_does_not_overwrite(mock_ctx, tmp_path):
    """A non-empty haplotig file must not be touched / zeroed out."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.assembly_type = "hap1"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.release_version = 1

    (tmp_path / "sDipInt39.hap1.1.primary.curated.fa").write_text(">seq\n")
    existing = tmp_path / "sDipInt39.hap1.1.all_haplotigs.curated.fa"
    existing.write_text("ACGT" * 50)  # non-empty (>10 bytes)

    run_haplotig_files(mock_ctx)

    assert existing.read_text() == "ACGT" * 50  # unchanged


def test_run_haplotig_files_print_only(mock_ctx, tmp_path):
    """Print-only mode must not create any files."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.assembly_type = "hap1"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.release_version = 1
    mock_ctx.print_only = True

    run_haplotig_files(mock_ctx)

    created = list(tmp_path.glob("*.fa"))
    assert created == []


# ---------------------------------------------------------------------------
# run_hic_remapping
# ---------------------------------------------------------------------------


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_submits_command(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""

    hap1_fa = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_find_fa.return_value = hap1_fa
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    run_hic_remapping(mock_ctx)

    assert mock_run.called
    cmd = mock_run.call_args[0][0]
    assert "curationpretext.sh" in cmd
    assert str(hap1_fa) in cmd
    assert str(mock_ctx.hic_dir) in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_includes_teloseq(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = "--teloseq TTAGG"

    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    run_hic_remapping(mock_ctx)

    cmd = mock_run.call_args[0][0]
    assert "--teloseq TTAGG" in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_includes_email_when_set(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""
    mock_ctx.email = "curator@sanger.ac.uk"

    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    run_hic_remapping(mock_ctx)

    cmd = mock_run.call_args[0][0]
    assert "-N curator@sanger.ac.uk" in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_omits_email_when_unset(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""
    mock_ctx.email = ""

    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    run_hic_remapping(mock_ctx)

    cmd = mock_run.call_args[0][0]
    assert "-N " not in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_raises_when_no_fasta(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"

    mock_find_fa.side_effect = FileNotFoundError("No curated FASTA for 'hap1' found")

    with pytest.raises(FileNotFoundError):
        run_hic_remapping(mock_ctx)


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap2_submits_two_commands(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""

    hap1_fa = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    hap2_fa = tmp_path / "sDipInt39.1.hap2.primary.curated.fa"
    mock_find_fa.side_effect = [hap1_fa, hap2_fa]
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    run_hic_remapping(mock_ctx, haps=(1, 2))

    assert mock_run.call_count == 2
    cmds = [call[0][0] for call in mock_run.call_args_list]
    assert any(str(hap1_fa) in cmd for cmd in cmds)
    assert any(str(hap2_fa) in cmd for cmd in cmds)


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap2_exclusive_skips_hap1(mock_find_fa, mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""

    hap2_fa = tmp_path / "sDipInt39.1.hap2.primary.curated.fa"
    mock_find_fa.return_value = hap2_fa
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    run_hic_remapping(mock_ctx, haps=(2,))

    assert mock_run.call_count == 1
    assert str(hap2_fa) in mock_run.call_args_list[0][0][0]


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_assembly_override_bypasses_find_canonical(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    """--assembly is used directly for hap1; find_canonical_fa must NOT be called."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    custom_fa = Path("/custom/my_assembly.fa")
    run_hic_remapping(mock_ctx, assembly=custom_fa)

    mock_find_fa.assert_not_called()
    cmd = mock_run.call_args[0][0]
    assert str(custom_fa) in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hic_dir_override(mock_find_fa, mock_run, mock_ctx, tmp_path):
    """--hic-dir replaces ctx.hic_dir in the submitted command."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic_original")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""
    mock_find_fa.return_value = tmp_path / "sDipInt39.hap1.primary.curated.fa"
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    override_hic = Path("/custom/hic_dir")
    run_hic_remapping(mock_ctx, hic_dir=override_hic)

    cmd = mock_run.call_args[0][0]
    assert str(override_hic) in cmd
    assert "/lustre/hic_original" not in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_ont_dir_sets_read_type(mock_find_fa, mock_run, mock_ctx, tmp_path):
    """--ont-dir overrides long_reads_dir and forces read_type=ont."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""
    mock_find_fa.return_value = tmp_path / "sDipInt39.hap1.primary.curated.fa"
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    ont_path = Path("/custom/ont_dir")
    run_hic_remapping(mock_ctx, ont_dir=ont_path)

    cmd = mock_run.call_args[0][0]
    assert str(ont_path) in cmd
    assert "--read_type ont" in cmd


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hifi_dir_override(mock_find_fa, mock_run, mock_ctx, tmp_path):
    """--hifi-dir replaces long_reads_dir; read_type stays hifi."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio_original")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = ""
    mock_find_fa.return_value = tmp_path / "sDipInt39.hap1.primary.curated.fa"
    mock_run.return_value = "Job <12345> is submitted to queue <oversubscribed>."

    hifi_path = Path("/custom/hifi_dir")
    run_hic_remapping(mock_ctx, hifi_dir=hifi_path)

    cmd = mock_run.call_args[0][0]
    assert str(hifi_path) in cmd
    assert "/lustre/pacbio_original" not in cmd
    assert "--read_type hifi" in cmd


def _hic_ctx_with_tracker(mock_ctx, tmp_path):
    """Point mock_ctx at tmp_path with a real tracker on an isolated registry."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.hic_dir = Path("/lustre/hic")
    mock_ctx.long_reads_dir = Path("/lustre/pacbio")
    mock_ctx.read_type = "hifi"
    mock_ctx.teloseq = "--teloseq TTAGG"
    mock_ctx.email = "curator@sanger.ac.uk"
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)
    return mock_ctx


def _seed_hic_run(ctx, tmp_path, status, *, job_id=None, step="hic_remapping", maps=True):
    """Append a hic_remapping record whose run dir holds hr + normal maps; return run_dir."""
    run_dir = tmp_path / step / "2026-09-24T10_00_00_hap1"
    maps_dir = run_dir / "pretext_maps_processed"
    maps_dir.mkdir(parents=True)
    if maps:
        (maps_dir / f"{ctx.tol_id}.hap1_hr.pretext").write_text("")
        (maps_dir / f"{ctx.tol_id}.hap1_normal.pretext").write_text("")
    seed_step(
        tmp_path,
        {
            "step": step,
            "timestamp": "2026-09-24T10_00_00",
            "status": status,
            "ticket_id": ctx.ticket_id,
            "tol_id": ctx.tol_id,
            "run_dir": str(run_dir),
            "job_id": job_id,
        },
    )
    return run_dir


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_submits_nextflow_with_epilogue(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    from grit.steps.post_curation.hic_remapping import _CURATIONPRETEXT_SCRIPT

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    input_fa = tmp_path / "sDipInt39.hap1.curated.fa"
    mock_find_fa.return_value = input_fa
    mock_run.return_value = "Job <770835> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx)

    assert mock_run.call_count == 1
    cmd = mock_run.call_args[0][0]
    record = ctx.tracker.history("hic_remapping")[-1]
    run_dir = record["run_dir"]

    argv = shlex.split(cmd)
    assert argv[:2] == ["bsub", "-Ep"]
    epilogue, opts, inner = argv[2], " ".join(argv[3:-1]), argv[-1]
    assert "_state-update" in epilogue
    assert f"--step hic_remapping --run-dir {run_dir} " in epilogue
    assert "--untracked" not in epilogue
    assert "-q oversubscribed" in opts
    assert "-M 1200" in opts
    assert f"-o {run_dir}/curationpretext_%J.log" in opts

    assert inner.startswith(f"cd {run_dir} && ")
    assert "module load grit" in inner
    assert f"bash {_CURATIONPRETEXT_SCRIPT} --map_order unsorted" in inner
    assert "$" not in inner
    for arg in (
        "--map_order unsorted",
        f"--input {input_fa}",
        "--sample sDipInt39.hap1",
        "--cram /lustre/hic",
        "--reads /lustre/pacbio/fasta",
        "--read_type hifi",
        f"--outdir {run_dir}",
        "--split_telomere true",
        "--teloseq TTAGG",
        "-N curator@sanger.ac.uk",
    ):
        assert arg in inner
    assert inner.endswith("-resume")

    assert record["status"] == "started"
    assert record["job_id"] == "770835"


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap2_untracked_epilogue(mock_find_fa, mock_run, mock_ctx, tmp_path):
    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    ctx.untracked = True
    mock_find_fa.return_value = tmp_path / "sDipInt39.hap2.curated.fa"
    mock_run.return_value = "Job <1> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, haps=(2,))

    epilogue = shlex.split(mock_run.call_args[0][0])[2]
    run_dir = ctx.tracker.history("hic_remapping_hap2")[-1]["run_dir"]
    assert f"--step hic_remapping_hap2 --run-dir {run_dir} " in epilogue
    assert epilogue.endswith(" --untracked")


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_in_flight_run_is_not_finished_or_resubmitted(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    import os

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    run_dir = _seed_hic_run(ctx, tmp_path, "started", job_id="770835")
    fa = tmp_path / "old.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (1, 1))
    mock_find_fa.return_value = fa

    run_hic_remapping(ctx)

    mock_run.assert_not_called()
    history = ctx.tracker.history("hic_remapping")
    assert len(history) == 1
    assert history[-1]["status"] == "started"
    assert history[-1]["run_dir"] == str(run_dir)


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_up_to_date_success_is_skipped(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    import os

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    _seed_hic_run(ctx, tmp_path, "success")
    fa = tmp_path / "old.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (1, 1))
    mock_find_fa.return_value = fa

    run_hic_remapping(ctx)

    mock_run.assert_not_called()
    assert len(ctx.tracker.history("hic_remapping")) == 1


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_fresh_fasta_ignores_an_up_to_date_map(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    """A chain that just rebuilt the FASTA remaps even when the map still looks newer."""
    import os

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    _seed_hic_run(ctx, tmp_path, "success")
    fa = tmp_path / "old.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (1, 1))
    mock_find_fa.return_value = fa
    mock_run.return_value = "Job <3> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, fresh_fasta=True)

    assert mock_run.call_count == 1


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_after_untrack_skips_until_forced(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    """Untracking the newest remap leaves the older one canonical; only --force remaps."""
    import os

    from grit.utils.helpers import find_canonical_map

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    older = _seed_hic_run(ctx, tmp_path, "success")
    newer = older.parent / "2026-09-24T11_00_00_hap1"
    older.rename(newer)
    seed_step(tmp_path, {**ctx.tracker.history("hic_remapping")[-1], "run_dir": str(newer)})
    older = _seed_hic_run(ctx, tmp_path, "success")
    ctx.tracker.untrack("hic_remapping", newer)
    fa = tmp_path / "old.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (1, 1))
    mock_find_fa.return_value = fa
    mock_run.return_value = "Job <5> is submitted to queue <oversubscribed>."

    assert find_canonical_map(ctx, "hap1").is_relative_to(older)
    run_hic_remapping(ctx)
    mock_run.assert_not_called()

    from grit.core.click_cli import cli

    config = Path(__file__).parent / "fixtures" / "test_config.yaml"
    with patch("grit.core.click_cli.build_context", return_value=ctx):
        args = ["--config", str(config), "hic-remapping", "-t", ctx.ticket_id, "--force"]
        result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert mock_run.call_count == 1


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_custom_assembly_ignores_an_up_to_date_map(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    """--assembly remaps hap1 from that file even when the map is newer than the canonical FASTA."""
    import os

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    _seed_hic_run(ctx, tmp_path, "success")
    fa = tmp_path / "old.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (1, 1))
    mock_find_fa.return_value = fa
    custom = tmp_path / "custom.fa"
    custom.write_text(">a\nA\n")
    mock_run.return_value = "Job <4> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, assembly=custom)

    assert mock_run.call_count == 1
    assert f"--input {custom}" in mock_run.call_args[0][0]


@pytest.mark.parametrize("status", ["success", "started"])
@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_newer_fasta_resubmits(
    mock_find_fa, mock_run, status, mock_ctx, tmp_path
):
    import os
    import time

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    run_dir = _seed_hic_run(ctx, tmp_path, status)
    for f in run_dir.rglob("*.pretext"):
        os.utime(f, (1, 1))
    fa = tmp_path / "new.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (time.time(), time.time()))
    mock_find_fa.return_value = fa
    mock_run.return_value = "Job <2> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx)

    assert mock_run.call_count == 1
    assert f"--input {fa}" in mock_run.call_args[0][0]
    assert ctx.tracker.history("hic_remapping")[-1]["job_id"] == "2"


def _submitted_samples(mock_run):
    return [c[0][0].split("--sample ")[1].split()[0] for c in mock_run.call_args_list]


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap2_skips_hap1_with_up_to_date_map(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    import os

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    _seed_hic_run(ctx, tmp_path, "success")
    fa = tmp_path / "old.fa"
    fa.write_text(">a\nA\n")
    os.utime(fa, (1, 1))
    mock_find_fa.return_value = fa
    mock_run.return_value = "Job <3> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, haps=(1, 2))

    assert _submitted_samples(mock_run) == ["sDipInt39.hap2"]
    assert len(ctx.tracker.history("hic_remapping")) == 1


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap2_reruns_hap1_with_stale_map(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    import os

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    run_dir = _seed_hic_run(ctx, tmp_path, "success")
    for f in run_dir.rglob("*.pretext"):
        os.utime(f, (1, 1))
    fa = tmp_path / "new.fa"
    fa.write_text(">a\nA\n")
    mock_find_fa.return_value = fa
    mock_run.return_value = "Job <3> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, haps=(1, 2))

    assert _submitted_samples(mock_run) == ["sDipInt39.hap1", "sDipInt39.hap2"]


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap2_does_not_resubmit_in_flight_hap1(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    """A just-submitted hap1 run (no map yet) is in flight even though no map is up to date."""
    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    run_dir = _seed_hic_run(ctx, tmp_path, "started", job_id="770835", maps=False)
    fa = tmp_path / "new.fa"
    fa.write_text(">a\nA\n")
    mock_find_fa.return_value = fa
    mock_run.return_value = "Job <3> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, haps=(1, 2))

    assert _submitted_samples(mock_run) == ["sDipInt39.hap2"]
    history = ctx.tracker.history("hic_remapping")
    assert [r["run_dir"] for r in history] == [str(run_dir)]
    assert history[-1]["status"] == "started"


def test_cli_hic_remapping_hap2_runs_both_and_skips_up_to_date_hap1_in_dry_run(
    tmp_path, monkeypatch
):
    """`hic-remapping --hap2` remaps both haps; a second run skips both (maps newer than FASTA)."""
    from grit.core.click_cli import cli

    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)
    fixtures_dir = Path(__file__).parent / "fixtures"
    common_args = [
        "--config",
        str(fixtures_dir / "test_config.yaml"),
        "--yaml",
        str(fixtures_dir / "uoEpiScra1_hap1_hap2.yaml"),
        "--dry-run",
    ]
    runner = CliRunner()
    assert runner.invoke(cli, [*common_args, "pretext-to-asm"]).exit_code == 0

    for _ in range(2):
        result = runner.invoke(cli, [*common_args, "hic-remapping", "--hap2"])
        assert result.exit_code == 0, result.output

    workdir = tmp_path / "uoEpiScra1_hap1_hap2"
    assert len(list((workdir / "hic_remapping").iterdir())) == 1
    assert len(list((workdir / "hic_remapping_hap2").iterdir())) == 1
    assert "up to date with the canonical FASTA" in result.output


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_print_only_passes_full_command(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = True
    mock_find_fa.return_value = tmp_path / "sDipInt39.hap1.curated.fa"
    mock_run.return_value = ""

    run_hic_remapping(mock_ctx)

    cmd, print_only = mock_run.call_args[0]
    assert print_only is True
    assert cmd.startswith("bsub -Ep '")
    assert "curationpretext.sh" in cmd and "--split_telomere true" in cmd
    assert "/config/steps/hic_remapping_nf.config" in cmd

    assert "hic_remapping_high_mem.config" not in cmd

    run_hic_remapping(mock_ctx, keep_work=True)
    assert "hic_remapping_nf.config" not in mock_run.call_args[0][0]

    run_hic_remapping(mock_ctx, high_mem=True)
    assert "/config/steps/hic_remapping_high_mem.config" in mock_run.call_args[0][0]


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_dry_run_hap1_only(mock_find_fa, mock_run, mock_ctx, tmp_path):
    """dry_run with default haps=(1,) must skip the nextflow submission
    entirely and track a fake hap1 pretext map only."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)

    run_hic_remapping(mock_ctx)

    mock_run.assert_not_called()
    mock_find_fa.assert_not_called()

    hap1_pretext = mock_ctx.tracker.get_output("hic_remapping", "hap1_pretext")
    assert hap1_pretext is not None
    assert Path(hap1_pretext).exists()

    assert mock_ctx.tracker.history("hic_remapping_hap2") == []


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_dry_run_hap2(mock_find_fa, mock_run, mock_ctx, tmp_path):
    """dry_run with run_hap2=True must additionally track a fake hap2 pretext map,
    tracked separately under hic_remapping_hap2."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)

    run_hic_remapping(mock_ctx, haps=(1, 2))

    mock_run.assert_not_called()
    mock_find_fa.assert_not_called()

    hap1_pretext = mock_ctx.tracker.get_output("hic_remapping", "hap1_pretext")
    hap2_pretext = mock_ctx.tracker.get_output("hic_remapping_hap2", "hap2_pretext")
    assert hap1_pretext is not None and Path(hap1_pretext).exists()
    assert hap2_pretext is not None and Path(hap2_pretext).exists()
    # named as curationpretext names them: <tol_id>.<hap>_{hr,normal}.pretext
    hap2_normal = mock_ctx.tracker.get_output("hic_remapping_hap2", "hap2_normal_pretext")
    assert Path(hap2_normal).name == f"{mock_ctx.tol_id}.{mock_ctx.hap2_prefix}_normal.pretext"


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_dry_run_hap2_exclusive_skips_hap1(
    mock_find_fa, mock_run, mock_ctx, tmp_path
):
    """dry_run with haps=(2,) must fake hap2 only."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)

    run_hic_remapping(mock_ctx, haps=(2,))

    mock_run.assert_not_called()
    mock_find_fa.assert_not_called()

    assert mock_ctx.tracker.history("hic_remapping") == []
    hap2_pretext = mock_ctx.tracker.get_output("hic_remapping_hap2", "hap2_pretext")
    assert hap2_pretext is not None
    assert Path(hap2_pretext).exists()


# ---------------------------------------------------------------------------
# run_qv
# ---------------------------------------------------------------------------


def _fake_merqury(written=("sDipInt39.qv", "sDipInt39.completeness.stats")):
    """_run side effect: the kmer_completeness.sh call writes *written* into its run dir."""

    def run(cmd, print_only=False):
        if "kmer_completeness.sh" in cmd:
            run_dir = Path(cmd.split(" && cd ")[1].split(" && ")[0])
            for name in written:
                (run_dir / name).write_text("x\n")
        return ""

    return run


@patch("grit.steps.post_curation.qv._run")
def test_run_qv_runs_in_workdir_and_copies_to_curated(mock_run, mock_ctx, tmp_path):
    ctx = _qv_ctx(mock_ctx, tmp_path)
    mock_run.side_effect = _fake_merqury()

    run_qv(ctx)

    run_dir = ctx.tracker.latest_run_dir("qv")
    assert run_dir.parent == tmp_path / "qv"
    script_cmd, copy_cmd = (c[0][0] for c in mock_run.call_args_list)
    assert "module load grit" in script_cmd
    assert f"cd {run_dir} && bash " in script_cmd
    assert "kmer_completeness.sh sDipInt39 1 " in script_cmd
    assert f"{ctx.assembly_curated_dir} {ctx.assembly_draft_dir}" in script_cmd
    assert f"> {run_dir}/kmer_completeness.log 2>&1" in script_cmd
    qv_dir = ctx.assembly_curated_dir / "merquryk"
    assert copy_cmd == (
        f"mkdir -p {qv_dir} && cp {run_dir}/sDipInt39.* {run_dir}/merqury.* {qv_dir}/"
    )
    assert ctx.tracker.get_output("qv", "qv") == str(run_dir / "sDipInt39.qv")
    assert ctx.tracker.get_output("qv", "completeness_stats") == str(
        run_dir / "sDipInt39.completeness.stats"
    )


@patch("grit.steps.post_curation.qv._run")
def test_run_qv_print_only(mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.print_only = True

    run_qv(mock_ctx)

    assert mock_run.called
    assert all(c[0][1] is True for c in mock_run.call_args_list)  # print_only passed through


def _qv_ctx(mock_ctx, tmp_path, *, untracked=False):
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.untracked = untracked
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)
    return mock_ctx


@pytest.mark.parametrize("written", [[], ["sDipInt39.qv"]])
@patch("grit.steps.post_curation.qv._run")
def test_run_qv_fails_the_run_when_outputs_are_missing(mock_run, mock_ctx, tmp_path, written):
    ctx = _qv_ctx(mock_ctx, tmp_path)
    mock_run.side_effect = _fake_merqury(written)

    with pytest.raises(RuntimeError, match="kmer_completeness.sh"):
        run_qv(ctx)

    assert mock_run.call_count == 1  # nothing copied to curated

    assert [r["status"] for r in ctx.tracker.history("qv")] == ["started", "failed"]


@patch("grit.steps.post_curation.qv._run")
def test_run_qv_fails_the_run_when_the_wrapper_errors(mock_run, mock_ctx, tmp_path):
    from grit.utils.helpers import CommandError

    ctx = _qv_ctx(mock_ctx, tmp_path)
    mock_run.side_effect = CommandError(1, "kmer_completeness.sh")

    with pytest.raises(CommandError):
        run_qv(ctx)

    assert [r["status"] for r in ctx.tracker.history("qv")] == ["started", "failed"]


@patch("grit.steps.post_curation.qv._run")
def test_run_qv_untracked_failure_keeps_the_marker(mock_run, mock_ctx, tmp_path):
    ctx = _qv_ctx(mock_ctx, tmp_path, untracked=True)

    with pytest.raises(RuntimeError):
        run_qv(ctx)

    assert [r["status"] for r in ctx.tracker.history("qv")] == ["untracked", "untracked"]


# ---------------------------------------------------------------------------
# finalize_for_qc
# ---------------------------------------------------------------------------


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_creates_curated_dir(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx,
    tmp_path,
):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    curated_fa = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    chr_list = tmp_path / "sDipInt39.1.hap1.chromosome.list.csv"
    haplotig = tmp_path / "sDipInt39.1.haplotigs.fa"
    remapped = str(
        tmp_path / "sDipInt39_curationpretext/pretext_maps_processed/sDipInt39_normal.pretext"
    )

    mock_find_fa.return_value = curated_fa
    mock_find_csv.return_value = chr_list
    # hap1 haplotig found; hap2 raises → touch
    mock_find_haplotigs.side_effect = [haplotig, FileNotFoundError("no haplotigs for hap2")]
    # glob calls: yaml/pta mismatch check (has_hap1=True, has_hap2 check still runs but
    # is irrelevant once has_hap1 is True), nfs_first_level, hap1 remapped pretext
    mock_glob.side_effect = [[f"{mock_ctx.tol_id}.hap1.1.curated.fa"], [], [], [remapped]]
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx)

    calls = [str(c) for c in mock_run.call_args_list]
    assert any("mkdir" in c for c in calls)
    assert any(str(curated_fa) in c for c in calls)
    assert any(str(chr_list) in c for c in calls)
    assert any(str(haplotig) in c for c in calls)
    # hap2 haplotigs not found — empty file created
    assert any("touch" in c and "hap2" in c and "all_haplotigs" in c for c in calls)


@pytest.mark.parametrize("hap2_level", [None, "scaffold", "chromosome"])
@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_hap2_scaffold_level_gets_empty_chr_list(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    hap2_level,
    mock_ctx,
    tmp_path,
):
    """No hap2 map (or --hap-level 2=scaffold) → hap2 chr list emptied, so pp publishes scaffold."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    mock_find_fa.side_effect = FileNotFoundError("no fa")
    mock_find_haplotigs.side_effect = FileNotFoundError("no haplotigs")
    mock_find_csv.side_effect = lambda ctx, hap: tmp_path / f"{hap}.chromosome.list.csv"
    mock_glob.side_effect = [[f"{mock_ctx.tol_id}.hap1.1.curated.fa"], [], [], []]
    mock_run.return_value = ""

    finalize_for_qc(
        mock_ctx,
        hap1_map=Path("/hic/hap1_normal.pretext"),
        hap_level={2: hap2_level} if hap2_level else None,
    )

    calls = [str(c) for c in mock_run.call_args_list]
    hap2_chromosome = hap2_level == "chromosome"
    hap2_dest = "sDipInt39.hap2.1.primary.chromosome.list.csv"
    assert any(f"cp {tmp_path}/hap1.chromosome.list.csv" in c for c in calls)
    assert any(f"cp {tmp_path}/hap2.chromosome.list.csv" in c for c in calls) == hap2_chromosome
    assert any("truncate -s 0" in c and hap2_dest in c for c in calls) != hap2_chromosome


@pytest.mark.parametrize("mapped", [True, False])
def test_hap2_level_prompt_needs_explicit_yes(mapped, mock_ctx, monkeypatch):
    """The map-based guess is used only on y; N (the default) stops finalize-qc."""
    import click

    from grit.steps.post_curation import finalize_qc

    monkeypatch.setattr(finalize_qc.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(finalize_qc, "_hap_has_map", lambda ctx, n: mapped)
    mock_ctx.print_only = mock_ctx.dry_run = False
    haps = ["hap1", "hap2"]

    monkeypatch.setattr(finalize_qc.click, "confirm", lambda msg: True)
    expected = {"hap1", "hap2"} if mapped else {"hap1"}
    assert finalize_qc._chromosome_haps(mock_ctx, haps, {}, None) == expected

    monkeypatch.setattr(finalize_qc.click, "confirm", lambda msg: False)
    with pytest.raises(click.UsageError):
        finalize_qc._chromosome_haps(mock_ctx, haps, {}, None)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_registers_curated_dir_output(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_qv_run,
    mock_ctx,
    tmp_path,
):
    """finalize_qc.finish() must record the *actually used* dest_dir, so overrides
    (via the curated_dir= kwarg) are discoverable via tracker.get_output, not just
    the default ctx.assembly_curated_dir."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.post_curation.finalize_qc import finalize_for_qc

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)

    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_find_csv.return_value = tmp_path / "sDipInt39.1.hap1.chromosome.list.csv"
    mock_find_haplotigs.side_effect = [
        tmp_path / "sDipInt39.1.haplotigs.fa",
        FileNotFoundError("no haplotigs for hap2"),
    ]
    # yaml/pta mismatch check (has_hap1=True), nfs, remapped
    mock_glob.side_effect = [[f"{mock_ctx.tol_id}.hap1.1.curated.fa"], [], [], []]
    mock_run.return_value = ""

    override_dir = tmp_path / "custom_curated_dest"
    finalize_for_qc(mock_ctx, curated_dir=override_dir)

    assert mock_ctx.tracker.get_output("finalize_qc", "curated_dir") == str(override_dir)


@patch("grit.steps.post_curation.finalize_qc._run")
def test_finalize_for_qc_print_only(mock_run, mock_ctx, tmp_path):
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")
    mock_ctx.print_only = True
    mock_run.return_value = ""

    # Should not raise, just print commands
    finalize_for_qc(mock_ctx)

    calls = [str(c) for c in mock_run.call_args_list]
    assert any("mkdir" in c for c in calls)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_assembly_override(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx,
    tmp_path,
):
    """--hap1-assembly bypasses find_canonical_fa for hap1."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    custom_fa = Path("/custom/sDipInt39.hap1.renamed.fa")
    mock_find_csv.return_value = tmp_path / "chr.list.csv"
    mock_find_haplotigs.side_effect = FileNotFoundError("no haplotigs")
    # yaml/pta mismatch check (has_hap1=True), nfs, remapped
    mock_glob.side_effect = [[f"{mock_ctx.tol_id}.hap1.1.curated.fa"], [], [], []]
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx, hap1_assembly=custom_fa)

    mock_find_fa.assert_called_once_with(mock_ctx, "hap2")  # hap1 skipped
    calls = [str(c) for c in mock_run.call_args_list]
    assert any(str(custom_fa) in c for c in calls)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_hap2_map_copied_when_provided(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx,
    tmp_path,
):
    """--hap2-map triggers a second pretext map copy to NFS."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    hap1_pretext = Path("/hic/hap1_normal.pretext")
    hap2_pretext = Path("/hic/hap2_normal.pretext")

    mock_find_fa.side_effect = FileNotFoundError("no fa")
    mock_find_csv.side_effect = FileNotFoundError("no csv")
    mock_find_haplotigs.side_effect = FileNotFoundError("no haplotigs")
    # yaml/pta mismatch check (has_hap1=True), nfs
    # (hap1_map/hap2_map are both provided as overrides, so _copy_map never globs)
    mock_glob.side_effect = [[f"{mock_ctx.tol_id}.hap1.1.curated.fa"], [], []]
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx, hap1_map=hap1_pretext, hap2_map=hap2_pretext)

    calls = [str(c) for c in mock_run.call_args_list]
    hap1_dest = "sDipInt39.1.hap1.curated.pretext"
    hap2_dest = "sDipInt39.1.hap2.curated.pretext"
    assert any(hap1_dest in c for c in calls)
    assert any(hap2_dest in c for c in calls)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_primary_alternate_assembly_single_hap_output(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx,
    tmp_path,
):
    """primary/alternate assemblies: only hap1 files copied, no hap prefix in dest names."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "ilScoBasi3"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "primary"
    mock_ctx.hap2_prefix = "alternate"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "ilScoBasi3.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    hap1_fa = tmp_path / "ilScoBasi3.hap1.1.primary.curated.fa"
    chr_list = tmp_path / "ilScoBasi3.hap1.1.primary.chromosome.list.csv"
    haplotig = tmp_path / "ilScoBasi3.1.haplotigs.fa"

    mock_find_fa.return_value = hap1_fa
    mock_find_csv.return_value = chr_list
    mock_find_haplotigs.return_value = haplotig
    # yaml/pta mismatch check: no hap1/hap2-tokened curated fa on disk (has_hap1=False,
    # has_hap2=False) → matches YAML; then nfs, no remapped pretext
    mock_glob.side_effect = [[], [], [], []]
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx)

    calls = [str(c) for c in mock_run.call_args_list]
    # Dest filenames: no hap prefix — {tol_id}.{version}.{type}
    assert any("ilScoBasi3.1.primary.curated.fa" in c for c in calls)
    assert any("ilScoBasi3.1.all_haplotigs.curated.fa" in c for c in calls)
    assert any("ilScoBasi3.1.primary.chromosome.list.csv" in c for c in calls)
    # hap2/alternate files must NOT be copied
    assert not any("hap2" in c for c in calls), "hap2 file copied for primary/alternate assembly"
    assert not any("alternate" in c for c in calls), "'alternate' must not appear anywhere"
    assert not any("primary.1.primary" in c for c in calls), "double-primary in dest name"
    # find_canonical helpers called once (only for hap1), not twice
    assert mock_find_fa.call_count == 1
    assert mock_find_haplotigs.call_count == 1
    assert mock_find_csv.call_count == 1


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_primary_alternate_uses_additional_haplotigs_when_not_combined(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx_primary,
    tmp_path,
):
    """post_process_rc/GritJiraIssue expects "additional_haplotigs.curated.fa" (not
    "all_haplotigs.curated.fa") for primary/alternate assemblies whose YAML does not
    set combine_for_curation — mismatching this makes post-processing fail outright
    with a missing-file error."""
    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.tol_id = "ilBrySene2"
    mock_ctx_primary.release_version = 1
    assert mock_ctx_primary.combine_for_curation is False
    mock_ctx_primary.assembly_curated_dir = tmp_path / "curated" / "ilBrySene2.1"
    mock_ctx_primary.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    hap1_fa = tmp_path / "ilBrySene2.1.primary.curated.fa"
    chr_list = tmp_path / "ilBrySene2.1.primary.chromosome.list.csv"

    mock_find_fa.return_value = hap1_fa
    mock_find_csv.return_value = chr_list
    mock_find_haplotigs.side_effect = FileNotFoundError("no haplotigs")
    mock_glob.side_effect = [[], [], [], []]  # yaml/pta mismatch check x2, nfs, no remapped
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx_primary)

    calls = [str(c) for c in mock_run.call_args_list]
    assert any("ilBrySene2.1.additional_haplotigs.curated.fa" in c for c in calls)
    assert not any("all_haplotigs" in c for c in calls)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_haplotig_dest_name_mirrors_disk_over_combine_for_curation_flag(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx_primary,
    tmp_path,
):
    """Even when the YAML sets combine_for_curation=True, if pretext-to-asm's real
    output on disk is named "additional_haplotigs", the dest name must mirror
    that — the YAML flag is only a fallback for when nothing is found at all."""
    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.tol_id = "ilBrySene2"
    mock_ctx_primary.release_version = 1
    mock_ctx_primary.combine_for_curation = True
    mock_ctx_primary.assembly_curated_dir = tmp_path / "curated" / "ilBrySene2.1"
    mock_ctx_primary.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    hap1_fa = tmp_path / "ilBrySene2.1.primary.curated.fa"
    real_haplotigs = tmp_path / "ilBrySene2.1.additional_haplotigs.curated.fa"
    real_haplotigs.write_text(">h1\nACGT\n")

    mock_find_fa.return_value = hap1_fa
    mock_find_csv.return_value = tmp_path / "chr.list.csv"
    mock_find_haplotigs.return_value = real_haplotigs
    mock_glob.side_effect = [[], [], [], []]  # yaml/pta mismatch check x2, nfs, no remapped
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx_primary)

    calls = [str(c) for c in mock_run.call_args_list]
    expected_dest = "ilBrySene2.1.additional_haplotigs.curated.fa"
    assert any(str(real_haplotigs) in c and expected_dest in c for c in calls)
    assert not any("all_haplotigs" in c for c in calls)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_empty_placeholder_name_does_not_override_flag(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx_primary,
    tmp_path,
):
    """haplotig-files' empty all_haplotigs placeholder must not make a non-combined
    single-hap ticket publish all_haplotigs (pp expects additional_haplotigs)."""
    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.tol_id = "iyExySpon1"
    mock_ctx_primary.release_version = 1
    assert mock_ctx_primary.combine_for_curation is False
    mock_ctx_primary.assembly_curated_dir = tmp_path / "curated" / "iyExySpon1.1"
    mock_ctx_primary.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    placeholder = tmp_path / "iyExySpon1.1.all_haplotigs.curated.fa"
    placeholder.touch()

    mock_find_fa.return_value = tmp_path / "iyExySpon1.1.primary.curated.fa"
    mock_find_csv.return_value = tmp_path / "chr.list.csv"
    mock_find_haplotigs.return_value = placeholder
    mock_glob.side_effect = [[], [], [], []]
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx_primary)

    calls = [str(c) for c in mock_run.call_args_list]
    assert any(
        str(placeholder) in c and "iyExySpon1.1.additional_haplotigs.curated.fa" in c for c in calls
    )


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_raises_on_yaml_pta_mismatch(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx,
    tmp_path,
):
    """yaml declares primary/alternate but pretext-to-asm output has hap1+hap2 files."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "ilScoBasi3"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "primary"
    mock_ctx.hap2_prefix = "alternate"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "ilScoBasi3.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")
    mock_ctx.yaml_path = Path("/lustre/scratch122/tol/data/x/idOxyTril1.yaml")

    hap1_fa = tmp_path / "ilScoBasi3.hap1.1.primary.curated.fa"

    mock_glob.side_effect = [
        [str(hap1_fa)],  # yaml/pta mismatch check: hap1 curated fa present
        ["ilScoBasi3.hap2.1.primary.curated.fa"],  # yaml/pta mismatch check: hap2 too
    ]

    with pytest.raises(ValueError, match="assembly types don't match") as exc_info:
        finalize_for_qc(mock_ctx)

    assert str(mock_ctx.yaml_path) in str(exc_info.value)
    mock_find_fa.assert_not_called()
    mock_find_haplotigs.assert_not_called()
    mock_find_csv.assert_not_called()
    mock_run.assert_not_called()


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_raises_on_reverse_yaml_pta_mismatch(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_bsub,
    mock_ctx,
    tmp_path,
):
    """yaml declares hap1/hap2 but pretext-to-asm only produced an unprefixed
    (primary/alternate-style) curated fa — the curator never split haplotypes."""
    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "ilScoBasi3"
    mock_ctx.release_version = 1
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "ilScoBasi3.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")
    mock_ctx.yaml_path = Path("/lustre/scratch122/tol/data/x/ilScoBasi3.yaml")

    unprefixed_fa = tmp_path / "ilScoBasi3.1.primary.curated.fa"

    mock_glob.side_effect = [
        [],  # yaml/pta mismatch check: no hap1-tokened curated fa
        [],  # yaml/pta mismatch check: no hap2-tokened curated fa
        [str(unprefixed_fa)],  # yaml/pta mismatch check: unprefixed fa present instead
    ]

    with pytest.raises(ValueError, match="assembly types don't match") as exc_info:
        finalize_for_qc(mock_ctx)

    assert str(mock_ctx.yaml_path) in str(exc_info.value)
    mock_find_fa.assert_not_called()
    mock_find_haplotigs.assert_not_called()
    mock_find_csv.assert_not_called()
    mock_run.assert_not_called()


# ---------------------------------------------------------------------------
# run_qv — dry-run
# ---------------------------------------------------------------------------


@patch("grit.steps.post_curation.qv._run")
def test_run_qv_dry_run(mock_run, mock_ctx, tmp_path):
    """dry_run must not shell out, but must write stub merquryk files that
    _find_qv_outputs(ctx) resolves and registers on the tracker."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.dry_run = True
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"

    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)

    run_qv(mock_ctx)

    mock_run.assert_not_called()

    qv_file = mock_ctx.tracker.get_output("qv", "qv")
    completeness_file = mock_ctx.tracker.get_output("qv", "completeness_stats")
    assert qv_file is not None and Path(qv_file).exists()
    assert completeness_file is not None and Path(completeness_file).exists()
    assert Path(qv_file).parent.parent == tmp_path / "qv"
    merquryk = mock_ctx.assembly_curated_dir / "merquryk"
    assert (merquryk / "sDipInt39.qv").exists()
    assert (merquryk / "sDipInt39.completeness.stats").exists()


# ---------------------------------------------------------------------------
# finalize_for_qc — dry-run
# ---------------------------------------------------------------------------


@patch("grit.steps.post_curation.qv._run")
@patch("grit.steps.post_curation.finalize_qc._run")
def test_finalize_for_qc_dry_run_dual_hap(mock_run, mock_qv_run, mock_ctx, tmp_path):
    """dry_run for a hap1/hap2 assembly must skip the real pta-mismatch check and
    real _run calls entirely, write placeholder files for both haplotypes, and
    exercise qv's own dry-run branch (not the real kmer_completeness.sh call)
    since no merquryk dir exists yet."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.dry_run = True
    mock_ctx.hap1_prefix = "hap1"
    mock_ctx.hap2_prefix = "hap2"
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"

    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)

    finalize_for_qc(mock_ctx)

    # neither finalize_qc's real copy commands nor qv's real subprocess ran
    mock_run.assert_not_called()
    mock_qv_run.assert_not_called()

    dest_dir = mock_ctx.assembly_curated_dir
    assert (dest_dir / "sDipInt39.hap1.1.primary.curated.fa").exists()
    assert (dest_dir / "sDipInt39.hap2.1.primary.curated.fa").exists()
    # haplotig + chromosome-list placeholders, matching the real path's naming
    haplotig_suffix = (
        "all_haplotigs.curated.fa"
        if mock_ctx.combine_for_curation
        else "additional_haplotigs.curated.fa"
    )
    assert (dest_dir / f"sDipInt39.hap1.1.{haplotig_suffix}").exists()
    assert (dest_dir / f"sDipInt39.hap2.1.{haplotig_suffix}").exists()
    assert (dest_dir / "sDipInt39.hap1.1.primary.chromosome.list.csv").exists()
    assert (dest_dir / "sDipInt39.hap2.1.primary.chromosome.list.csv").exists()

    # qv's dry-run branch ran as part of finalize_qc's dry-run branch
    qv_file = mock_ctx.tracker.get_output("qv", "qv")
    assert qv_file is not None and Path(qv_file).exists()

    assert mock_ctx.tracker.get_output("finalize_qc", "curated_dir") == str(dest_dir)

    # finalize-qc's console output, qv's included, lands in its run dir
    run_log = (mock_ctx.tracker.latest_run_dir("finalize_qc") / "finalize_qc.log").read_text()
    assert "Step: QV analysis" in run_log
    assert "Curated dir" in run_log


@patch("grit.steps.post_curation.qv._run")
@patch("grit.steps.post_curation.finalize_qc._run")
def test_finalize_for_qc_dry_run_single_hap(mock_run, mock_qv_run, mock_ctx_primary, tmp_path):
    """dry_run for a primary/alternate assembly must write a placeholder for hap1
    only (mirroring is_single_hap(ctx) gating) and still cascade into qv's
    dry-run branch."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.tol_id = "ilHelSara1"
    mock_ctx_primary.release_version = 1
    mock_ctx_primary.dry_run = True
    mock_ctx_primary.assembly_curated_dir = tmp_path / "curated" / "ilHelSara1.1"

    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(
        mock_ctx_primary.ticket_id, mock_ctx_primary.tol_id, mock_ctx_primary.species, tmp_path
    )
    mock_ctx_primary.tracker = RunTracker(tmp_path, registry=reg)

    finalize_for_qc(mock_ctx_primary)

    mock_run.assert_not_called()
    mock_qv_run.assert_not_called()

    dest_dir = mock_ctx_primary.assembly_curated_dir
    assert (dest_dir / "ilHelSara1.1.primary.curated.fa").exists()
    haplotig_suffix = (
        "all_haplotigs.curated.fa"
        if mock_ctx_primary.combine_for_curation
        else "additional_haplotigs.curated.fa"
    )
    assert (dest_dir / f"ilHelSara1.1.{haplotig_suffix}").exists()
    assert (dest_dir / "ilHelSara1.1.primary.chromosome.list.csv").exists()
    # no hap2 file for a single-hap assembly
    assert not any(dest_dir.glob("ilHelSara1.*.hap2.*"))

    qv_file = mock_ctx_primary.tracker.get_output("qv", "qv")
    assert qv_file is not None and Path(qv_file).exists()

    assert mock_ctx_primary.tracker.get_output("finalize_qc", "curated_dir") == str(dest_dir)


# ---------------------------------------------------------------------------
# run_busco_synteny — dry-run
# ---------------------------------------------------------------------------


@patch("grit.steps.optional.busco_synteny._submit_bsub")
@patch("grit.steps.optional.busco_synteny.find_reheadered_reference")
@patch("grit.steps.optional.busco_synteny.find_canonical_fa")
def test_run_busco_synteny_dry_run_short_circuits(
    mock_find_fa, mock_find_ref, mock_bsub, mock_ctx, tmp_path
):
    """dry_run must skip reference/FASTA lookup + bsub submission entirely."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.optional.busco_synteny import run_busco_synteny

    mock_ctx.workdir = tmp_path
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)
    mock_ctx.dry_run = True

    run_busco_synteny(mock_ctx, lineage="insecta_odb10")

    mock_bsub.assert_not_called()
    mock_find_fa.assert_not_called()
    mock_find_ref.assert_not_called()

    png_path = mock_ctx.tracker.get_output("busco_synteny", "png")
    assert png_path is not None
    assert Path(png_path).exists()


# ---------------------------------------------------------------------------
# run_busco_curated — dry-run
# ---------------------------------------------------------------------------


@patch("grit.steps.optional.busco_curated._submit_bsub")
@patch("grit.steps.optional.busco_curated.find_canonical_fa")
def test_run_busco_curated_dry_run_short_circuits(
    mock_find_canonical_fa, mock_bsub, mock_ctx, tmp_path
):
    """dry_run must skip curated-FASTA lookup + bsub submission entirely and
    write its placeholder outputs into the tracked run_dir, flat, the way the
    real run leaves them."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.optional.busco_curated import run_busco_curated

    mock_ctx.workdir = tmp_path
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)
    mock_ctx.dry_run = True

    run_busco_curated(mock_ctx, lineage="insecta_odb10")

    mock_bsub.assert_not_called()
    mock_find_canonical_fa.assert_not_called()

    run_dir = mock_ctx.tracker.latest_run_dir("busco_curated")
    assert run_dir.is_dir()
    assert list(run_dir.glob("short_summary.specific.*.txt"))
    assert list(run_dir.glob("run_*/full_table.tsv"))
    outputs = mock_ctx.tracker.history("busco_curated")[-1]["outputs"]
    assert set(outputs) == {"summary", "full_table"}


# ---------------------------------------------------------------------------
# run_post_curation — dry-run end to end
# ---------------------------------------------------------------------------


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.pretext_to_asm._run")
def test_run_post_curation_dry_run_tracks_every_sub_step(
    mock_pta_run, mock_hic_run, mock_ctx, tmp_path
):
    """dry_run must flow through pretext_to_asm, haplotig_files, and hic_remapping
    without any real subprocess, and every tracked sub-step's fake output must
    be resolvable afterwards (proving the composite needs no branch of its own)."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.post_curation.post_curation import run_post_curation

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)

    run_post_curation(mock_ctx, run_hap2=True)

    mock_pta_run.assert_not_called()
    mock_hic_run.assert_not_called()

    hap1_fa = mock_ctx.tracker.get_output("pretext_to_asm", "hap1_fa")
    assert hap1_fa is not None and Path(hap1_fa).exists()

    hap1_pretext = mock_ctx.tracker.get_output("hic_remapping", "hap1_pretext")
    hap2_pretext = mock_ctx.tracker.get_output("hic_remapping_hap2", "hap2_pretext")
    assert hap1_pretext is not None and Path(hap1_pretext).exists()
    assert hap2_pretext is not None and Path(hap2_pretext).exists()

    # haplotig_files has no tracker output specs — it's a plain local file-existence
    # check/touch step, unaffected by dry_run — verify its real effect directly.
    pta_run_dir = Path(hap1_fa).parent
    assert (
        pta_run_dir / f"{mock_ctx.tol_id}.hap1.{mock_ctx.release_version}.all_haplotigs.curated.fa"
    ).exists()
    assert (
        pta_run_dir / f"{mock_ctx.tol_id}.hap2.{mock_ctx.release_version}.all_haplotigs.curated.fa"
    ).exists()


# ---------------------------------------------------------------------------
# haplotig-files CLI — dry-run
# ---------------------------------------------------------------------------


def test_cli_haplotig_files_dry_run_chains_after_pretext_to_asm_dry_run(tmp_path, monkeypatch):
    """`grit --dry-run haplotig-files` must no longer raise UsageError, and —
    chained after a real `grit --dry-run pretext-to-asm` run against the same
    isolated workdir — must create empty haplotig files for both haps of the
    dual-hap fixture ticket."""
    from grit.core.click_cli import cli

    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)

    fixtures_dir = Path(__file__).parent / "fixtures"
    config_path = str(fixtures_dir / "test_config.yaml")
    yaml_path = str(fixtures_dir / "uoEpiScra1_hap1_hap2.yaml")
    common_args = ["--config", config_path, "--yaml", yaml_path, "--dry-run"]

    runner = CliRunner()

    result_pta = runner.invoke(cli, [*common_args, "pretext-to-asm"])
    assert result_pta.exit_code == 0, result_pta.output

    result_haplotig = runner.invoke(cli, [*common_args, "haplotig-files"])
    assert result_haplotig.exit_code == 0, result_haplotig.output

    # --ticket wasn't given, so the ticket_id (and dry-run workdir, which is
    # keyed by ticket_id, not tol_id) is derived from the --yaml filename stem.
    workdir = tmp_path / "uoEpiScra1_hap1_hap2"
    pta_run_dir = Path(next((workdir / "pretext_to_asm").iterdir()))
    assert list(pta_run_dir.glob("uoEpiScra1.hap1.*.all_haplotigs.curated.fa"))
    assert list(pta_run_dir.glob("uoEpiScra1.hap2.*.all_haplotigs.curated.fa"))


# ---------------------------------------------------------------------------
# run_post_processing — dry-run must never reach the real registry/subprocess
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "jira_count, hap2_content, refused",
    [
        (1, "SUPER_1,1,yes\n", "truncate -s 0"),
        (1, "", None),
        (2, "SUPER_1,1,yes\n", None),
        (2, "", "--hap-level N=chromosome"),
    ],
)
def test_pp_refuses_hap2_chr_list_disagreeing_with_jira(
    jira_count, hap2_content, refused, mock_ctx, tmp_path
):
    """Jira count disagreeing with hap2's list (1 + non-empty, 2 + empty) → refuse with the fix."""
    import click

    from grit.steps.post_curation.post_processing import _refuse_chr_lists_against_jira

    mock_ctx.assembly_curated_dir = tmp_path
    mock_ctx.chromosome_list_files = jira_count
    for hap, content in (("hap1", "SUPER_1,1,yes\n"), ("hap2", hap2_content)):
        (tmp_path / f"{mock_ctx.tol_id}.{hap}.1.primary.chromosome.list.csv").write_text(content)

    if refused:
        with pytest.raises(click.UsageError, match=refused):
            _refuse_chr_lists_against_jira(mock_ctx)
    else:
        _refuse_chr_lists_against_jira(mock_ctx)


@patch("grit.core.registry.RegistryManager.mark_done")
@patch("grit.steps.post_curation.post_processing.subprocess.run")
def test_run_post_processing_dry_run_skips_subprocess_and_mark_done(
    mock_subprocess_run, mock_mark_done, mock_ctx, tmp_path
):
    """dry_run must return before the real `subprocess.run(["bash"], ...)` call
    and before `RegistryManager().mark_done(ctx.ticket_id)` — the real, non-dry-run-
    isolated default registry — is ever reached."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.post_curation.post_processing import run_post_processing

    mock_ctx.workdir = tmp_path
    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(tmp_path, registry=registry)
    mock_ctx.dry_run = True

    run_post_processing(mock_ctx)

    mock_subprocess_run.assert_not_called()
    mock_mark_done.assert_not_called()

    status = registry.find_ticket(mock_ctx.ticket_id)["status"]
    assert status != "done"


@patch("grit.core.registry.RegistryManager.mark_done")
@patch("grit.steps.post_curation.post_processing.subprocess.run")
def test_run_post_processing_dry_run_succeeds_without_existing_workdir(
    mock_subprocess_run, mock_mark_done, mock_ctx, tmp_path
):
    """dry_run must not require ctx.workdir to already exist on disk — every
    other dry-run step creates its own directories on demand via
    tracker.start(create_dir=True), so post_processing shouldn't be the one
    exception that needs `grit --dry-run setup` to have run first."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.post_curation.post_processing import run_post_processing

    mock_ctx.workdir = tmp_path / "does_not_exist_yet"
    assert not mock_ctx.workdir.exists()

    registry = RegistryManager(registry_dir=tmp_path / "registry")
    registry.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, mock_ctx.workdir)
    mock_ctx.tracker = RunTracker(mock_ctx.workdir, registry=registry)
    mock_ctx.dry_run = True

    run_post_processing(mock_ctx)

    mock_subprocess_run.assert_not_called()
    mock_mark_done.assert_not_called()


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_ships_the_canonical_map_not_the_newest_run_dir(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_qv_run,
    mock_ctx,
    tmp_path,
):
    """A ticket can hold many hic_remapping runs. The map that ships is the
    canonical one, so an untracked newer run must not be picked up."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")

    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    tracker = RunTracker(tmp_path, registry=reg)
    mock_ctx.tracker = tracker

    def _map(stamp):
        processed = tmp_path / "hic_remapping" / stamp / "pretext_maps_processed"
        processed.mkdir(parents=True)
        path = processed / f"{mock_ctx.tol_id}.hap1_normal.pretext"
        path.write_bytes(b"map")
        return path

    kept = _map("2026-01-01T00_00_00")
    tracker.finish(
        "hic_remapping",
        kept.parent.parent,
        "success",
        outputs={"hap1_normal_pretext": str(kept)},
    )
    rejected = _map("2026-01-02T00_00_00")
    tracker.finish(
        "hic_remapping",
        rejected.parent.parent,
        "success",
        outputs={"hap1_normal_pretext": str(rejected)},
        untracked=True,
    )

    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_find_csv.return_value = tmp_path / "sDipInt39.1.hap1.chromosome.list.csv"
    mock_find_haplotigs.side_effect = FileNotFoundError("no haplotigs")
    # only the yaml-vs-pretext-to-asm type check needs a real answer; every
    # other glob in the step is irrelevant here.
    calls = {"n": 0}

    def _glob(pattern):
        calls["n"] += 1
        return [f"{mock_ctx.tol_id}.hap1.1.curated.fa"] if calls["n"] == 1 else []

    mock_glob.side_effect = _glob
    mock_run.return_value = ""

    finalize_for_qc(mock_ctx)

    map_copies = [str(c) for c in mock_run.call_args_list if "curated.pretext" in str(c)]
    assert map_copies, "no pretext map was copied"
    assert any(str(kept) in c for c in map_copies)
    assert not any(str(rejected) in c for c in map_copies)


@patch("grit.steps.post_curation.qv.run_qv")
@patch("grit.steps.post_curation.finalize_qc._run")
@patch("grit.steps.post_curation.finalize_qc.glob.glob")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_chr_list")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_haplotigs")
@patch("grit.steps.post_curation.finalize_qc.find_canonical_fa")
def test_finalize_for_qc_fails_its_run_when_qv_fails(
    mock_find_fa,
    mock_find_haplotigs,
    mock_find_csv,
    mock_glob,
    mock_run,
    mock_qv_run,
    mock_ctx,
    tmp_path,
):
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.release_version = 1
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / "sDipInt39.1"
    mock_ctx.curated_pretext_maps_nfs = Path("/nfs/curated_pretext_maps")
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)
    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.primary.curated.fa"
    mock_find_csv.return_value = tmp_path / "sDipInt39.1.hap1.chromosome.list.csv"
    mock_find_haplotigs.side_effect = FileNotFoundError("no haplotigs")
    mock_glob.side_effect = lambda pattern: (
        [f"{mock_ctx.tol_id}.hap1.1.curated.fa"] if "curated.fa" in pattern else []
    )
    mock_run.return_value = ""
    mock_qv_run.side_effect = RuntimeError("kmer_completeness.sh wrote no .qv")

    with pytest.raises(RuntimeError):
        finalize_for_qc(mock_ctx)

    statuses = [r["status"] for r in mock_ctx.tracker.history("finalize_qc")]
    assert statuses == ["started", "failed"]


# ---------------------------------------------------------------------------
# run_busco_curated — output location and tracked outputs
# ---------------------------------------------------------------------------


def _busco_ctx(mock_ctx, tmp_path):
    """print-only ctx with a tracker, so the step takes its real run_dir path."""
    from grit.core.run_tracker import RunTracker

    mock_ctx.print_only = True
    mock_ctx.workdir = tmp_path
    mock_ctx.tracker = RunTracker(tmp_path, print_only=True)
    return mock_ctx


@patch("grit.steps.optional.busco_curated._submit_bsub")
def test_busco_curated_runs_from_its_own_run_dir(mock_bsub, mock_ctx, tmp_path):
    """Without a cd the job inherits the submitting shell's cwd, so BUSCO's
    busco_downloads/ and its output land wherever grit happened to be run."""
    from grit.steps.optional.busco_curated import run_busco_curated

    ctx = _busco_ctx(mock_ctx, tmp_path)
    mock_bsub.return_value = "12345"

    run_busco_curated(ctx, "insecta_odb10")

    inner_cmd = mock_bsub.call_args[0][0]
    assert inner_cmd.startswith(f"cd {tmp_path / 'busco_curated'}/")


@patch("grit.steps.optional.busco_curated._submit_bsub")
def test_busco_curated_passes_a_name_to_o_and_the_dir_to_out_path(mock_bsub, mock_ctx, tmp_path):
    """BUSCO's -o is a name, not a path: given an absolute path it strips the
    leading slash and recreates the whole tree under the cwd."""
    from grit.steps.optional.busco_curated import run_busco_curated

    ctx = _busco_ctx(mock_ctx, tmp_path)
    mock_bsub.return_value = "12345"

    run_busco_curated(ctx, "insecta_odb10")

    inner_cmd = mock_bsub.call_args[0][0]
    tokens = inner_cmd.split()
    out_name = tokens[tokens.index("-o") + 1]
    out_path = tokens[tokens.index("--out_path") + 1]
    cd_target = tokens[tokens.index("cd") + 1]

    assert "/" not in out_name
    assert out_path == cd_target
    # BUSCO refuses to write into the non-empty run dir and -f would rm -rf it
    # (LSF logs and its own cwd included), so it stages into a subdir that is
    # flattened into the run dir on success.
    assert f"mv {cd_target}/{out_name}/* {cd_target}/" in inner_cmd
    assert f"rmdir {cd_target}/{out_name}" in inner_cmd
    assert " -f" not in inner_cmd


@patch("grit.steps.optional.busco_curated._submit_bsub")
def test_busco_curated_lineage_defaults_to_yaml(mock_bsub, mock_ctx, tmp_path):
    """--lineage is optional: the ticket YAML's busco_lineage is used instead."""
    from grit.steps.optional.busco_curated import run_busco_curated

    ctx = _busco_ctx(mock_ctx, tmp_path)
    ctx.yaml_data["busco_lineage"] = "mollusca_odb10"
    mock_bsub.return_value = "12345"

    run_busco_curated(ctx)

    assert "/lineages/mollusca_odb10 " in mock_bsub.call_args[0][0]


@patch("grit.steps.optional.busco_curated._submit_bsub")
def test_busco_curated_without_any_lineage_is_a_usage_error(mock_bsub, mock_ctx, tmp_path):
    """No flag and no YAML value must fail before anything is started or submitted."""
    import click

    from grit.steps.optional.busco_curated import run_busco_curated

    ctx = _busco_ctx(mock_ctx, tmp_path)
    ctx.yaml_data.pop("busco_lineage", None)

    with pytest.raises(click.UsageError):
        run_busco_curated(ctx)
    mock_bsub.assert_not_called()


def test_resolve_lineage_rejects_one_not_installed(mock_ctx, tmp_path, monkeypatch):
    """A YAML odb10 lineage when only odb12 is installed fails and names what is there."""
    import click

    from grit.steps.optional import busco_curated

    (tmp_path / "mollusca_odb12").mkdir()
    (tmp_path / "insecta_odb12").mkdir()
    monkeypatch.setattr(busco_curated, "_BUSCO_LINEAGES", str(tmp_path))
    mock_ctx.print_only = False
    mock_ctx.dry_run = False

    assert busco_curated.resolve_lineage(mock_ctx, "mollusca_odb12") == "mollusca_odb12"
    with pytest.raises(click.UsageError, match="Available: mollusca_odb12;"):
        busco_curated.resolve_lineage(mock_ctx, "mollusca_odb10")


def test_busco_curated_output_specs_are_registered(tmp_path):
    """Without specs the bsub -Ep epilogue re-globs nothing and the run is
    recorded as success with no outputs at all."""
    from grit.utils.helpers import _get_step_specs, collect_outputs

    specs = _get_step_specs("busco_curated")
    assert specs, "busco_curated has no _OUTPUT_SPECS wired into _get_step_specs"

    tol_id = "ilRecLeuc5"
    (tmp_path / "run_lepidoptera_odb10").mkdir()
    summary = tmp_path / "short_summary.specific.lepidoptera_odb10.busco_out.txt"
    summary.write_text("C:97.0%\n")
    full_table = tmp_path / "run_lepidoptera_odb10" / "full_table.tsv"
    full_table.write_text("# Busco id\n")

    outputs = collect_outputs(specs, tmp_path, tol_id, hap1="hap1", hap2="hap2")

    assert str(summary) in outputs.values()
    assert str(full_table) in outputs.values()


@patch("grit.steps.optional.busco_curated._submit_bsub")
def test_busco_curated_analyses_the_canonical_hap1_fasta(mock_bsub, mock_ctx, tmp_path):
    """The old glob took sorted(matches)[-1] from the pretext_to_asm dir, which
    on a dual-hap ticket is hap2 — and could be a haplotig FASTA on a single-hap
    one. BUSCO must run on hap1's canonical assembly."""
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker
    from grit.steps.optional.busco_curated import run_busco_curated

    mock_ctx.workdir = tmp_path
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)

    pta_dir = tmp_path / "pretext_to_asm" / "2026-01-01T00_00_00"
    pta_dir.mkdir(parents=True)
    hap1_fa = pta_dir / f"{mock_ctx.tol_id}.hap1.1.primary.curated.fa"
    hap2_fa = pta_dir / f"{mock_ctx.tol_id}.hap2.1.primary.curated.fa"
    haplotigs = pta_dir / f"{mock_ctx.tol_id}.hap1.1.all_haplotigs.curated.fa"
    for f in (hap1_fa, hap2_fa, haplotigs):
        f.write_text(">seq\nACGT\n")
    mock_ctx.tracker.finish(
        "pretext_to_asm",
        pta_dir,
        "success",
        outputs={"hap1_fa": str(hap1_fa), "hap2_fa": str(hap2_fa)},
    )
    mock_bsub.return_value = "12345"

    run_busco_curated(mock_ctx, "insecta_odb10")

    inner_cmd = mock_bsub.call_args[0][0]
    tokens = inner_cmd.split()
    assert tokens[tokens.index("-i") + 1] == str(hap1_fa)


def test_curationpretext_script_runs_main_nf_from_the_loaded_wrapper(tmp_path):
    """The repo script finds main.nf via the wrapper on PATH and runs nextflow in the foreground."""
    import subprocess

    from grit.steps.post_curation.hic_remapping import _CURATIONPRETEXT_SCRIPT

    main_nf = tmp_path / "pipeline" / "main.nf"
    main_nf.parent.mkdir()
    main_nf.touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curationpretext.sh").write_text(
        f'nxf_run_command="nextflow run   {main_nf}"\nbsub ... $nxf_run_command\n'
    )
    (bin_dir / "curationpretext.sh").chmod(0o755)
    (bin_dir / "nextflow").write_text(
        '#!/bin/sh\necho "SENDMAIL $(command -v sendmail)"\necho "NEXTFLOW $*"\n'
    )
    (bin_dir / "nextflow").chmod(0o755)

    env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
    result = subprocess.run(
        ["bash", str(_CURATIONPRETEXT_SCRIPT), "--sample", "x.hap1", "-resume"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )

    assert result.returncode == 0, result.stderr
    assert f"NEXTFLOW run {main_nf} -profile sanger,singularity -ansi-log false" in result.stdout
    assert result.stdout.rstrip().endswith("--sample x.hap1 -resume")
    assert f"SENDMAIL {_CURATIONPRETEXT_SCRIPT.parent / 'mail' / 'sendmail'}" in result.stdout


def test_curationpretext_script_fails_without_main_nf(tmp_path):
    import subprocess

    from grit.steps.post_curation.hic_remapping import _CURATIONPRETEXT_SCRIPT

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curationpretext.sh").write_text("bsub nextflow run nothing\n")
    (bin_dir / "curationpretext.sh").chmod(0o755)

    result = subprocess.run(
        ["bash", str(_CURATIONPRETEXT_SCRIPT), "--sample", "x"],
        capture_output=True,
        text=True,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        cwd=tmp_path,
    )

    assert result.returncode != 0
    assert "cannot locate curationpretext main.nf" in result.stderr


@pytest.mark.parametrize("dry_run", [False, True])
@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_hic_remapping_hap2_is_refused_on_a_single_hap_ticket(
    mock_find_fa, mock_run, mock_ctx_primary, tmp_path, dry_run
):
    """Trace T7: hic-remapping --hap2 on a primary ticket would publish hap1's map as
    the alternate's. Refuse before any run is started or submitted."""
    import click

    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx_primary.workdir = tmp_path
    mock_ctx_primary.dry_run = dry_run
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(
        mock_ctx_primary.ticket_id, mock_ctx_primary.tol_id, mock_ctx_primary.species, tmp_path
    )
    mock_ctx_primary.tracker = RunTracker(tmp_path, registry=reg)

    with pytest.raises(click.UsageError, match="single-haplotype"):
        run_hic_remapping(mock_ctx_primary, haps=(2,))

    mock_run.assert_not_called()
    assert mock_ctx_primary.tracker.history() == []


# ---------------------------------------------------------------------------
# busco-synteny lineage default / finalize_for_qc runs busco-curated
# ---------------------------------------------------------------------------


@patch("grit.steps.optional.busco_synteny._submit_bsub")
@patch("grit.steps.optional.busco_synteny.find_reheadered_reference")
@patch("grit.steps.optional.busco_synteny.find_canonical_fa")
def test_busco_synteny_lineage_defaults_to_yaml(
    mock_find_fa, mock_find_ref, mock_bsub, mock_ctx, tmp_path
):
    """--lineage is optional: the ticket YAML's busco_lineage is used instead."""
    from grit.steps.optional.busco_synteny import run_busco_synteny

    mock_ctx.print_only = True
    mock_ctx.workdir = tmp_path
    mock_ctx.tracker = None
    mock_ctx.yaml_data["busco_lineage"] = "mollusca_odb10"
    mock_find_ref.return_value = tmp_path / "ref.fa"
    mock_find_fa.return_value = tmp_path / "q.fa"

    run_busco_synteny(mock_ctx)

    assert "-l mollusca_odb10 " in mock_bsub.call_args[0][0]


@patch("grit.steps.optional.busco_synteny._submit_bsub")
def test_busco_synteny_without_any_lineage_is_a_usage_error(mock_bsub, mock_ctx):
    import click

    from grit.steps.optional.busco_synteny import run_busco_synteny

    mock_ctx.yaml_data.pop("busco_lineage", None)
    with pytest.raises(click.UsageError):
        run_busco_synteny(mock_ctx)
    mock_bsub.assert_not_called()


def _finalize_dry_ctx(mock_ctx, tmp_path):
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    mock_ctx.workdir = tmp_path
    mock_ctx.dry_run = True
    mock_ctx.assembly_curated_dir = tmp_path / "curated" / f"{mock_ctx.tol_id}.1"
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, mock_ctx.tol_id, mock_ctx.species, tmp_path)
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)
    return mock_ctx


def test_finalize_for_qc_runs_busco_curated_with_yaml_lineage(mock_ctx, tmp_path):
    ctx = _finalize_dry_ctx(mock_ctx, tmp_path)
    ctx.yaml_data["busco_lineage"] = "mollusca_odb10"

    finalize_for_qc(ctx)

    assert ctx.tracker.get_output("busco_curated", "summary") is not None


def test_finalize_for_qc_lineage_flag_covers_a_yaml_without_one(mock_ctx, tmp_path):
    ctx = _finalize_dry_ctx(mock_ctx, tmp_path)
    ctx.yaml_data.pop("busco_lineage", None)

    finalize_for_qc(ctx, lineage="mollusca_odb10")

    assert ctx.tracker.get_output("busco_curated", "summary") is not None


def test_finalize_for_qc_does_not_resubmit_busco_in_flight(mock_ctx, tmp_path):
    ctx = _finalize_dry_ctx(mock_ctx, tmp_path)
    ctx.yaml_data["busco_lineage"] = "mollusca_odb10"
    ctx.tracker.start("busco_curated", ctx.ticket_id, ctx.tol_id)

    finalize_for_qc(ctx)

    assert [r["status"] for r in ctx.tracker.history("busco_curated")] == ["started"]


def test_finalize_for_qc_without_lineage_skips_busco_and_succeeds(mock_ctx, tmp_path, caplog):
    ctx = _finalize_dry_ctx(mock_ctx, tmp_path)
    ctx.yaml_data.pop("busco_lineage", None)

    finalize_for_qc(ctx)

    assert ctx.tracker.history("busco_curated") == []
    assert ctx.tracker.history("finalize_qc")[-1]["status"] == "success"
    assert "Skipping busco-curated" in caplog.text


# ---------------------------------------------------------------------------
# hap3+ (polyploid): hic-remapping --hap N, finalize-qc levels, pp count
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "flags, haps",
    [([], {1}), (["--hap", "3", "--hap", "4"], {3, 4}), (["--hap2", "--hap", "3"], {1, 2, 3})],
)
def test_cli_hic_remapping_hap_flags_union(flags, haps, mock_ctx):
    """--hap N names exactly those haplotypes; --hap2 adds hap1 and hap2 to them."""
    from grit.core.click_cli import cli

    config = Path(__file__).parent / "fixtures" / "test_config.yaml"
    with (
        patch("grit.core.click_cli.build_context", return_value=mock_ctx),
        patch("grit.steps.post_curation.hic_remapping.run_hic_remapping") as mock_hic,
    ):
        args = ["--config", str(config), "hic-remapping", "-t", mock_ctx.ticket_id, *flags]
        result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert set(mock_hic.call_args.kwargs["haps"]) == haps


@patch("grit.utils.helpers._run")
@patch("grit.steps.post_curation.hic_remapping.find_canonical_fa")
def test_run_hic_remapping_hap3_hap4_submit_only_those(mock_find_fa, mock_run, mock_ctx, tmp_path):
    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    mock_find_fa.side_effect = lambda ctx, hap: tmp_path / f"sDipInt39.{hap}.1.curated.fa"
    mock_run.return_value = "Job <7> is submitted to queue <oversubscribed>."

    run_hic_remapping(ctx, haps=(3, 4))

    assert _submitted_samples(mock_run) == ["sDipInt39.hap3", "sDipInt39.hap4"]
    assert ctx.tracker.history("hic_remapping") == []
    for n in (3, 4):
        records = ctx.tracker.history(f"hic_remapping_hap{n}")
        assert records[-1]["status"] == "started" and records[-1]["job_id"] == "7"
        assert f"hic_remapping_hap{n}" in mock_run.call_args_list[n - 3][0][0]


@patch("grit.utils.helpers._run")
def test_run_hic_remapping_unknown_hap_raises_before_starting(mock_run, mock_ctx, tmp_path):
    """--hap 5 on a ticket with no hap5 FASTA fails without a stranded started record."""
    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)

    with pytest.raises(FileNotFoundError):
        run_hic_remapping(ctx, haps=(5,))

    mock_run.assert_not_called()
    assert ctx.tracker.history("hic_remapping_hap5") == []


def test_run_hic_remapping_dry_run_hap3(mock_ctx, tmp_path):
    from grit.utils.helpers import find_canonical_map

    ctx = _hic_ctx_with_tracker(mock_ctx, tmp_path)
    ctx.dry_run = True

    run_hic_remapping(ctx, haps=(3,))

    normal = ctx.tracker.get_output("hic_remapping_hap3", "hap3_normal_pretext")
    assert Path(normal).name == "sDipInt39.hap3_normal.pretext"
    assert find_canonical_map(ctx, "hap3") == Path(normal)


def _four_hap_finalize(mock_ctx, tmp_path, monkeypatch, mapped=(1,), **kwargs):
    """Run finalize_for_qc on RC-4924's shape (hap1..hap4); return the _run commands."""
    from grit.steps.post_curation import finalize_qc

    mock_ctx.workdir = tmp_path
    mock_ctx.tol_id = "daHomAlpi1"
    mock_ctx.release_version = 1
    mock_ctx.assembly_curated_dir = tmp_path / "curated"
    mock_ctx.curated_pretext_maps_nfs = tmp_path / "nfs"
    monkeypatch.setattr(finalize_qc.sys.stdin, "isatty", lambda: False, raising=False)
    monkeypatch.setattr(finalize_qc, "curated_haps", lambda ctx: ["hap1", "hap2", "hap3", "hap4"])
    monkeypatch.setattr(finalize_qc, "_hap_has_map", lambda ctx, n: n in mapped)
    monkeypatch.setattr(finalize_qc, "_raise_if_yaml_pta_mismatch", lambda ctx: None)
    monkeypatch.setattr(finalize_qc, "_run_busco_if_missing", lambda ctx, lineage: None)
    monkeypatch.setattr(finalize_qc, "find_canonical_fa", lambda ctx, h: tmp_path / f"{h}.fa")
    monkeypatch.setattr(
        finalize_qc, "find_canonical_chr_list", lambda ctx, h: tmp_path / f"{h}.csv"
    )
    monkeypatch.setattr(finalize_qc, "find_canonical_map", lambda ctx, h: tmp_path / f"{h}.pt")

    def _no_haplotigs(ctx, hap):
        raise FileNotFoundError(hap)

    monkeypatch.setattr(finalize_qc, "find_canonical_haplotigs", _no_haplotigs)
    with (
        patch("grit.steps.post_curation.finalize_qc._run", return_value="") as mock_run,
        patch("grit.steps.post_curation.qv.run_qv"),
    ):
        finalize_for_qc(mock_ctx, **kwargs)
    return [c[0][0] for c in mock_run.call_args_list]


def test_finalize_qc_four_haps_copies_all_and_publishes_hap1_at_chromosome_level(
    mock_ctx, tmp_path, monkeypatch
):
    cmds = _four_hap_finalize(mock_ctx, tmp_path, monkeypatch)

    curated = tmp_path / "curated"
    for hap in ("hap1", "hap2", "hap3", "hap4"):
        assert f"cp {tmp_path}/{hap}.fa {curated}/daHomAlpi1.{hap}.1.primary.curated.fa" in cmds
        assert any(c.startswith("touch") and f".{hap}.1." in c and "haplotigs" in c for c in cmds)
    assert any(c.startswith(f"cp {tmp_path}/hap1.csv") for c in cmds)
    for hap in ("hap2", "hap3", "hap4"):
        assert f"truncate -s 0 {curated}/daHomAlpi1.{hap}.1.primary.chromosome.list.csv" in cmds
    maps = [c for c in cmds if ".pt " in c]
    assert len(maps) == 1 and "daHomAlpi1.1.hap1.curated.pretext" in maps[0]


@pytest.mark.parametrize(
    "hap_level, chrom",
    [
        ({3: "chromosome"}, {"hap1", "hap3"}),
        ({1: "scaffold"}, set()),
        ({2: "chromosome"}, {"hap1", "hap2"}),
    ],
)
def test_finalize_qc_hap_level_sets_each_haplotype(
    hap_level, chrom, mock_ctx, tmp_path, monkeypatch
):
    cmds = _four_hap_finalize(mock_ctx, tmp_path, monkeypatch, hap_level=hap_level)

    for hap in ("hap1", "hap2", "hap3", "hap4"):
        copied = any(c.startswith(f"cp {tmp_path}/{hap}.csv") for c in cmds)
        assert copied == (hap in chrom)


def test_finalize_qc_scaffold_level_haplotype_keeps_its_map(mock_ctx, tmp_path, monkeypatch):
    cmds = _four_hap_finalize(
        mock_ctx, tmp_path, monkeypatch, mapped=(1, 3), hap_level={3: "scaffold"}
    )

    assert any("daHomAlpi1.1.hap3.curated.pretext" in c for c in cmds)
    assert any(c.startswith("truncate -s 0") and ".hap3.1." in c for c in cmds)


@pytest.mark.parametrize("mode", ["real", "print_only", "dry_run"])
def test_finalize_qc_refuses_more_than_two_chromosome_level_haps(
    mode, mock_ctx, tmp_path, monkeypatch
):
    """hap2 and hap3 both have maps → three candidates; grit never picks, in any mode."""
    import click

    if mode != "real":
        setattr(mock_ctx, mode, True)
    with pytest.raises(click.UsageError, match="--hap-level 3=scaffold"):
        _four_hap_finalize(mock_ctx, tmp_path, monkeypatch, mapped=(1, 2, 3))
    assert not (tmp_path / "curated").exists()


def test_finalize_qc_three_candidates_resolved_by_hap_level(mock_ctx, tmp_path, monkeypatch):
    cmds = _four_hap_finalize(
        mock_ctx, tmp_path, monkeypatch, mapped=(1, 2, 3), hap_level={3: "scaffold"}
    )
    assert any(c.startswith(f"cp {tmp_path}/hap2.csv") for c in cmds)


def test_finalize_qc_hap_level_leaving_three_chromosome_haps_raises(
    mock_ctx, tmp_path, monkeypatch
):
    import click

    with pytest.raises(click.UsageError, match="at most 2"):
        _four_hap_finalize(
            mock_ctx, tmp_path, monkeypatch, hap_level={2: "chromosome", 3: "chromosome"}
        )


def test_cli_finalize_qc_hap_level_and_hidden_hap2_level_alias(mock_ctx):
    from grit.core.click_cli import cli

    config = Path(__file__).parent / "fixtures" / "test_config.yaml"
    base = ["--config", str(config), "finalize-qc", "-t", mock_ctx.ticket_id]
    runner = CliRunner()
    with (
        patch("grit.core.click_cli.build_context", return_value=mock_ctx),
        patch("grit.steps.post_curation.finalize_qc.finalize_for_qc") as mock_fqc,
    ):
        args = [*base, "--hap-level", "3=chromosome", "--hap2-level", "scaffold"]
        result = runner.invoke(cli, args)
        assert result.exit_code == 0, result.output
        assert mock_fqc.call_args.kwargs["hap_level"] == {2: "scaffold", 3: "chromosome"}
        assert runner.invoke(cli, [*base, "--hap-level", "3=chromo"]).exit_code != 0
        assert "--hap2-level" not in runner.invoke(cli, [*base, "--help"]).output


@pytest.mark.parametrize(
    "contents, jira, refused",
    [
        ({"hap1": "x", "hap2": "", "hap3": "", "hap4": ""}, 1, False),
        ({"hap1": "x", "hap2": "", "hap3": "", "hap4": ""}, 2, True),
        ({"hap1": "x", "hap2": "", "hap3": "x", "hap4": ""}, 2, False),
        ({"hap1": "x", "hap2": "x", "hap3": "x", "hap4": ""}, 2, True),
    ],
)
def test_pp_counts_chr_lists_over_all_haplotypes(
    contents, jira, refused, mock_ctx, tmp_path, monkeypatch
):
    import click

    from grit.steps.post_curation import post_processing

    monkeypatch.setattr(post_processing, "curated_haps", lambda ctx: list(contents))
    mock_ctx.assembly_curated_dir = tmp_path
    mock_ctx.chromosome_list_files = jira
    for hap, content in contents.items():
        (tmp_path / f"{mock_ctx.tol_id}.{hap}.1.primary.chromosome.list.csv").write_text(content)

    if refused:
        with pytest.raises(click.UsageError, match="Chromosome list files"):
            post_processing._refuse_chr_lists_against_jira(mock_ctx)
    else:
        post_processing._refuse_chr_lists_against_jira(mock_ctx)


def test_copy_map_warns_when_map_predates_fasta(mock_ctx, tmp_path, caplog):
    """A Hi-C map older than its canonical FASTA is still copied, with a warning naming both."""
    import os

    from grit.steps.post_curation.finalize_qc import _copy_map

    pretext, fasta = tmp_path / "old_normal.pretext", tmp_path / "new.fa"
    pretext.write_text("")
    fasta.write_text("")
    os.utime(pretext, (1, 1))
    with (
        patch("grit.steps.post_curation.finalize_qc.find_canonical_map", return_value=pretext),
        patch("grit.steps.post_curation.finalize_qc.find_canonical_fa", return_value=fasta),
        patch("grit.steps.post_curation.hic_remapping.find_canonical_fa", return_value=fasta),
        patch("grit.steps.post_curation.finalize_qc._run") as mock_run,
    ):
        _copy_map(mock_ctx, "hic_remapping", "hap1", tmp_path, None)

    assert mock_run.called
    assert str(pretext) in caplog.text and str(fasta) in caplog.text
