"""Tests for run_fastga / run_fastga_stats steps."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from grit.core.registry import RegistryManager
from grit.core.run_tracker import RunTracker
from grit.steps.optional.fastga import (
    _is_super,
    _print_top1_table,
    _read_top1_table,
    run_fastga,
    run_fastga_stats,
)

_FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _attach_tracker(ctx, tmp_path):
    ctx.workdir = tmp_path
    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(ctx.ticket_id, ctx.tol_id, ctx.species, tmp_path)
    ctx.tracker = RunTracker(tmp_path, registry=reg)


# ---------------------------------------------------------------------------
# run_fastga
# ---------------------------------------------------------------------------


@patch("grit.steps.optional.fastga._submit_bsub")
@patch("grit.steps.optional.fastga.find_reheadered_reference")
@patch("grit.steps.optional.fastga.find_canonical_fa")
def test_run_fastga_inner_cmd_no_longer_runs_top_targets_script(
    mock_find_fa, mock_find_ref, mock_bsub, mock_ctx, tmp_path
):
    mock_ctx.workdir = tmp_path / "workdir"
    mock_ctx.tol_id = "sDipInt39"
    mock_ctx.print_only = False

    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.curated.fa"
    mock_find_ref.return_value = tmp_path / "reference" / "GCA_000001_reheader.fna"
    mock_bsub.return_value = "12345"

    run_fastga(mock_ctx)

    mock_bsub.assert_called_once()
    inner_cmd = mock_bsub.call_args[0][0]

    assert "FastGA_dot_dgenies_stats.sh" in inner_cmd
    assert "paf_top_targets_by_coverage.py" not in inner_cmd


@patch("grit.steps.optional.fastga._submit_bsub")
@patch("grit.steps.optional.fastga.find_reheadered_reference")
@patch("grit.steps.optional.fastga.find_canonical_fa")
def test_run_fastga_inner_cmd_plots_overview_without_masking_fastga_exit(
    mock_find_fa, mock_find_ref, mock_bsub, mock_ctx, tmp_path
):
    mock_ctx.workdir = tmp_path / "workdir"
    mock_ctx.print_only = False
    mock_find_fa.return_value = tmp_path / "sDipInt39.1.hap1.curated.fa"
    mock_find_ref.return_value = tmp_path / "reference" / "GCA_000001_reheader.fna"
    mock_bsub.return_value = "12345"

    run_fastga(mock_ctx)

    inner_cmd = mock_bsub.call_args[0][0]
    fastga_part, plot_part = inner_cmd.split(" && { ")
    assert "FastGA_dot_dgenies_stats.sh" in fastga_part
    assert "rename-and-orient" not in fastga_part
    assert "rename-and-orient --plot-only --paf " in plot_part
    assert "GCA_000001_vs_sDipInt39_FastGA.paf " in plot_part
    assert "--output-prefix GCA_000001_vs_sDipInt39_FastGA " in plot_part
    assert "--min-coverage 0.1" in plot_part
    assert "|| echo 'WARNING: alignment overview plot failed' >&2; }" in plot_part
    assert inner_cmd.endswith("; }")
    assert '"' not in inner_cmd


@pytest.mark.parametrize(
    ("fastga_exit", "plot_exit", "job_exit"), [(0, 0, 0), (0, 1, 0), (3, 0, 3), (3, 1, 3)]
)
def test_run_fastga_job_exit_status_is_fastgas_not_the_plots(
    fastga_exit, plot_exit, job_exit, mock_ctx, tmp_path
):
    """Run the real inner_cmd with stub tools: a failed plot never fails the job."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "FastGA_dot_dgenies_stats.sh").write_text(f"exit {fastga_exit}\n")
    plotter = tmp_path / "rename-and-orient"
    plotter.write_text(f"#!/bin/sh\nexit {plot_exit}\n")
    plotter.chmod(0o755)
    _attach_tracker(mock_ctx, tmp_path)
    mock_ctx.print_only = False

    with (
        patch("grit.steps.optional.fastga._SCRIPTS_DIR", scripts),
        patch("grit.steps.optional.fastga.module_cmd", return_value="true"),
        patch("grit.steps.optional.fastga.shutil.which", return_value=str(plotter)),
        patch("grit.steps.optional.fastga.find_canonical_fa", return_value=tmp_path / "a.fa"),
        patch(
            "grit.steps.optional.fastga.find_reheadered_reference",
            return_value=tmp_path / "ref_reheader.fna",
        ),
        patch("grit.steps.optional.fastga._submit_bsub", return_value="1") as mock_bsub,
    ):
        run_fastga(mock_ctx)

    inner_cmd = mock_bsub.call_args[0][0]
    result = subprocess.run(["sh", "-c", inner_cmd], capture_output=True, text=True)
    assert result.returncode == job_exit
    assert ("plot failed" in result.stderr) == (fastga_exit == 0 and plot_exit != 0)


def test_fastga_output_specs_no_longer_include_top_targets():
    from grit.steps.optional.fastga import _OUTPUT_SPECS

    keys = [spec[0] for spec in _OUTPUT_SPECS]
    assert "idx" in keys
    assert "paf" in keys
    assert "plot" in keys
    assert "top_targets_summary" not in keys
    assert "top1_targets" not in keys


def test_fastga_stats_output_specs_include_top_targets():
    from grit.steps.optional.fastga import _OUTPUT_SPECS_STATS

    keys = [spec[0] for spec in _OUTPUT_SPECS_STATS]
    assert keys == ["top1_targets"]


def test_is_super():
    assert _is_super("SUPER_1")
    assert _is_super("SUPER_W_HAP1")
    assert not _is_super("scaffold_unloc_1")
    assert not _is_super("chr1")


def test_read_top1_table(tmp_path):
    top1_file = tmp_path / "x.top1_targets.tsv"
    top1_file.write_text(
        "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\n"
        "SUPER_1\tchr1\t500\t50.00\n"
        "SUPER_2\tchr3\t800\t80.00\n"
    )

    rows = _read_top1_table(top1_file)

    assert rows == [
        ("SUPER_1", "chr1", "500", "50.00"),
        ("SUPER_2", "chr3", "800", "80.00"),
    ]


@patch("grit.steps.optional.fastga._submit_bsub")
@patch("grit.steps.optional.fastga.find_reheadered_reference")
@patch("grit.steps.optional.fastga.find_canonical_fa")
def test_run_fastga_dry_run_short_circuits(
    mock_find_fa, mock_find_ref, mock_bsub, mock_ctx, tmp_path
):
    """dry_run must skip reference/FASTA lookup + bsub submission entirely."""
    _attach_tracker(mock_ctx, tmp_path)
    mock_ctx.dry_run = True

    run_fastga(mock_ctx)

    mock_bsub.assert_not_called()
    mock_find_fa.assert_not_called()
    mock_find_ref.assert_not_called()

    paf_path = mock_ctx.tracker.get_output("fastga", "paf")
    assert paf_path is not None
    assert Path(paf_path).exists()
    plot_path = mock_ctx.tracker.get_output("fastga", "plot")
    assert plot_path == paf_path.removesuffix(".paf") + ".alignments_overview.pdf"
    assert Path(plot_path).exists()


# ---------------------------------------------------------------------------
# _print_top1_table
# ---------------------------------------------------------------------------


def test_print_top1_table_prints_table(tmp_path, capsys):
    top1_file = tmp_path / "GCA_x_vs_y.top1_targets.tsv"
    top1_file.write_text(
        "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\nSUPER_1\tchr1\t500\t50.00\n"
    )

    _print_top1_table(top1_file)

    out = capsys.readouterr().out
    assert "SUPER_1" in out
    assert "chr1" in out
    assert "500" in out
    assert "50.00" in out


def test_print_top1_table_filters_to_super_scaffolds(tmp_path, capsys):
    top1_file = tmp_path / "GCA_x_vs_y.top1_targets.tsv"
    top1_file.write_text(
        "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\n"
        "SUPER_1\tchr1\t500\t50.00\n"
        "scaffold_unloc_1\tchr2\t200\t20.00\n"
    )

    _print_top1_table(top1_file)

    out = capsys.readouterr().out
    assert "SUPER_1" in out
    assert "scaffold_unloc_1" not in out


def test_print_top1_table_warns_when_no_super_rows(tmp_path, caplog):
    top1_file = tmp_path / "GCA_x_vs_y.top1_targets.tsv"
    top1_file.write_text(
        "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\n"
        "scaffold_unloc_1\tchr2\t200\t20.00\n"
    )

    _print_top1_table(top1_file)

    assert "No SUPER_* rows found" in caplog.text


# ---------------------------------------------------------------------------
# run_fastga_stats
# ---------------------------------------------------------------------------


@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_raises_when_no_paf_found(mock_find_latest_dir, mock_ctx, tmp_path):
    run_dir = tmp_path / "fastga_run"
    run_dir.mkdir()
    mock_find_latest_dir.return_value = run_dir

    try:
        run_fastga_stats(mock_ctx)
        raise AssertionError("expected FileNotFoundError")
    except FileNotFoundError:
        pass


@patch("grit.steps.optional.fastga._run")
@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_runs_coverage_script_against_latest_paf(
    mock_find_latest_dir, mock_run, mock_ctx, tmp_path, capsys
):
    fastga_dir = tmp_path / "fastga_run"
    fastga_dir.mkdir()
    (fastga_dir / "GCA_x_vs_y_FastGA.paf").write_text("fake paf\n")
    mock_find_latest_dir.return_value = fastga_dir
    mock_ctx.tracker = None
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = False

    def _fake_run(cmd, print_only):
        top1_path = Path(cmd.split("--top1-out ")[1].split(" ")[0])
        top1_path.write_text(
            "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\n"
            "SUPER_1\tchr1\t500\t50.00\n"
        )
        return ""

    mock_run.side_effect = _fake_run

    run_fastga_stats(mock_ctx)

    mock_run.assert_called_once()
    cmd = mock_run.call_args[0][0]
    assert "paf_top_targets_by_coverage.py" in cmd
    assert "GCA_x_vs_y_FastGA.paf" in cmd
    assert mock_run.call_args[0][1] is False

    out = capsys.readouterr().out
    assert "SUPER_1" in out


@patch("grit.steps.optional.fastga._run")
@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_print_only_skips_execution_and_table(
    mock_find_latest_dir, mock_run, mock_ctx, tmp_path, capsys
):
    fastga_dir = tmp_path / "fastga_run"
    fastga_dir.mkdir()
    (fastga_dir / "GCA_x_vs_y_FastGA.paf").write_text("fake paf\n")
    mock_find_latest_dir.return_value = fastga_dir
    mock_ctx.tracker = None
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = True
    mock_run.return_value = ""

    run_fastga_stats(mock_ctx)

    mock_run.assert_called_once()
    assert mock_run.call_args[0][1] is True
    assert not (tmp_path / "fastga_stats").exists()
    assert capsys.readouterr().out.count("SUPER_1") == 0


@patch("grit.steps.optional.fastga._run")
@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_finishes_failed_when_run_raises(
    mock_find_latest_dir, mock_run, mock_ctx, tmp_path
):
    """A failing _run() call must finish the tracker as "failed" (with
    untracked threaded through) rather than leaving the run stuck "started",
    and must re-raise the original exception."""
    fastga_dir = tmp_path / "fastga_run"
    fastga_dir.mkdir()
    (fastga_dir / "GCA_x_vs_y_FastGA.paf").write_text("fake paf\n")
    mock_find_latest_dir.return_value = fastga_dir
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = False
    mock_ctx.untracked = False

    run_dir = tmp_path / "fastga_stats" / "run1"
    run_dir.mkdir(parents=True)
    mock_ctx.tracker = MagicMock()
    mock_ctx.tracker.start.return_value = run_dir

    mock_run.side_effect = RuntimeError("script blew up")

    try:
        run_fastga_stats(mock_ctx)
        raise AssertionError("expected RuntimeError to propagate")
    except RuntimeError:
        pass

    mock_ctx.tracker.finish.assert_called_once_with(
        "fastga_stats", run_dir, "failed", untracked=False
    )


@patch("grit.steps.optional.fastga.collect_outputs")
@patch("grit.steps.optional.fastga._run")
@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_finishes_failed_when_no_top1_output(
    mock_find_latest_dir, mock_run, mock_collect_outputs, mock_ctx, tmp_path
):
    """A "successful" _run() that produces no top1_targets output must still
    finish the tracker as "failed", not "success", and must raise."""
    fastga_dir = tmp_path / "fastga_run"
    fastga_dir.mkdir()
    (fastga_dir / "GCA_x_vs_y_FastGA.paf").write_text("fake paf\n")
    mock_find_latest_dir.return_value = fastga_dir
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = False
    mock_ctx.untracked = True

    run_dir = tmp_path / "fastga_stats" / "run1"
    run_dir.mkdir(parents=True)
    mock_ctx.tracker = MagicMock()
    mock_ctx.tracker.start.return_value = run_dir

    mock_run.return_value = ""
    mock_collect_outputs.return_value = {}

    try:
        run_fastga_stats(mock_ctx)
        raise AssertionError("expected FileNotFoundError to propagate")
    except FileNotFoundError:
        pass

    mock_ctx.tracker.finish.assert_called_once_with(
        "fastga_stats", run_dir, "failed", untracked=True
    )


def test_run_fastga_stats_dry_run_top1_targets_content_is_parseable(mock_ctx, tmp_path, capsys):
    """The dry-run fake top1_targets.tsv content must be parseable by the real
    _read_top1_table function, and the table must print, without touching
    the fastga step or running any subprocess."""
    _attach_tracker(mock_ctx, tmp_path)
    mock_ctx.dry_run = True

    run_fastga_stats(mock_ctx)

    top1_path = Path(mock_ctx.tracker.get_output("fastga_stats", "top1_targets"))
    rows = _read_top1_table(top1_path)

    assert len(rows) == 10
    assert ("SUPER_7", "chrX") in {row[:2] for row in rows}
    assert all(_is_super(row[0]) for row in rows)
    assert "SUPER_1" in capsys.readouterr().out


@patch("grit.steps.optional.fastga._run")
@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_skips_rerun_when_top1_already_exists(
    mock_find_latest_dir, mock_run, mock_ctx, tmp_path, capsys
):
    """A prior fastga_stats run with a top1_targets file matching the current
    PAF's prefix must be reused instead of re-running the coverage script."""
    fastga_dir = tmp_path / "fastga_run"
    fastga_dir.mkdir()
    (fastga_dir / "GCA_x_vs_y_FastGA.paf").write_text("fake paf\n")

    stats_dir = tmp_path / "fastga_stats" / "2026-01-01T00_00_00"
    stats_dir.mkdir(parents=True)
    (stats_dir / "GCA_x_vs_y.top1_targets.tsv").write_text(
        "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\nSUPER_1\tchr1\t500\t50.00\n"
    )

    mock_find_latest_dir.side_effect = lambda ctx, step: {
        "fastga": fastga_dir,
        "fastga_stats": stats_dir,
    }[step]
    mock_ctx.tracker = None
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = False

    run_fastga_stats(mock_ctx)

    mock_run.assert_not_called()
    out = capsys.readouterr().out
    assert "SUPER_1" in out


@patch("grit.steps.optional.fastga._run")
@patch("grit.steps.optional.fastga.find_latest_dir")
def test_run_fastga_stats_reruns_when_prefix_differs(
    mock_find_latest_dir, mock_run, mock_ctx, tmp_path, capsys
):
    """A prior fastga_stats run for a *different* PAF prefix must not be
    reused — the coverage script still runs against the current PAF."""
    fastga_dir = tmp_path / "fastga_run"
    fastga_dir.mkdir()
    (fastga_dir / "GCA_x_vs_y_FastGA.paf").write_text("fake paf\n")

    stats_dir = tmp_path / "fastga_stats" / "2026-01-01T00_00_00"
    stats_dir.mkdir(parents=True)
    (stats_dir / "GCA_other_vs_y.top1_targets.tsv").write_text(
        "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\nSUPER_9\tchr9\t900\t90.00\n"
    )

    mock_find_latest_dir.side_effect = lambda ctx, step: {
        "fastga": fastga_dir,
        "fastga_stats": stats_dir,
    }[step]
    mock_ctx.tracker = None
    mock_ctx.workdir = tmp_path
    mock_ctx.print_only = False

    def _fake_run(cmd, print_only):
        top1_path = Path(cmd.split("--top1-out ")[1].split(" ")[0])
        top1_path.write_text(
            "curated_fa_chr\tref_fa_chr\taligned_length\tprc_of_ref_length\n"
            "SUPER_1\tchr1\t500\t50.00\n"
        )
        return ""

    mock_run.side_effect = _fake_run

    run_fastga_stats(mock_ctx)

    mock_run.assert_called_once()
    out = capsys.readouterr().out
    assert "SUPER_1" in out
    assert "SUPER_9" not in out


def test_cli_fastga_stats_dry_run_chains_after_fastga_dry_run(tmp_path, monkeypatch):
    """`grit --dry-run fastga-stats` must no longer raise UsageError, and — after
    a real `grit --dry-run fastga` run against the same isolated workdir —
    must print the fake SUPER_1 row from its own fastga_stats dry-run branch."""
    from grit.core.click_cli import cli

    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)

    config_path = str(_FIXTURES_DIR / "test_config.yaml")
    yaml_path = str(_FIXTURES_DIR / "uoEpiScra1_hap1_hap2.yaml")
    common_args = ["--config", config_path, "--yaml", yaml_path, "--dry-run"]

    runner = CliRunner()

    result_fastga = runner.invoke(cli, [*common_args, "fastga"])
    assert result_fastga.exit_code == 0, result_fastga.output

    result_stats = runner.invoke(cli, [*common_args, "fastga-stats"])
    assert result_stats.exit_code == 0, result_stats.output
    assert "SUPER_1" in result_stats.output
    assert "chr1" in result_stats.output


def test_no_reference_is_a_usage_error_not_a_traceback(mock_ctx, tmp_path):
    """Without find-reference, fastga and busco-synteny must fail with a clean tip."""
    import click
    import pytest

    from grit.utils.helpers import find_reheadered_reference

    _attach_tracker(mock_ctx, tmp_path)
    mock_ctx.print_only = False
    with pytest.raises(click.UsageError, match="find-reference"):
        find_reheadered_reference(mock_ctx)
