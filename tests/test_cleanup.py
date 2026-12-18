"""Tests for grit/core/cleanup.py."""

import json
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from grit.core.cleanup import plan_cleanup, run_cleanup
from grit.core.click_cli import cli
from grit.core.registry import RegistryManager
from grit.core.run_tracker import RunTracker
from tests.conftest import plain


class _FakeTracker:
    """Minimal tracker stub: no tracked run_dir, forces filesystem fallback (alphabetical last)."""

    def latest_run_dir(self, step, include_started=True):
        return None

    def run_dir_statuses(self, step):
        return {}


def _actions_for(kind, actions):
    return [p for k, p in actions if k == kind]


def test_fastk_index_files_in_kept_dir_are_flagged_delete(tmp_path):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "hic_remapping" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / ".foo.ktab.1").write_text("x")
    (run_dir / ".foo.post.3").write_text("x")
    (run_dir / "unrelated.txt").write_text("keep me alone")

    actions = plan_cleanup(workdir, "tolId1", _FakeTracker())

    deleted = _actions_for("delete", actions)
    assert run_dir / ".foo.ktab.1" in deleted
    assert run_dir / ".foo.post.3" in deleted
    # non-FastK, non-special files in a generic kept step dir are left alone
    assert run_dir / "unrelated.txt" not in deleted


def test_nextflow_scratch_in_kept_dir_is_deleted(tmp_path):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "hic_remapping" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / "work" / "ab").mkdir(parents=True)
    (run_dir / ".nextflow" / "cache").mkdir(parents=True)
    (run_dir / ".nextflow.log").write_text("log")
    (run_dir / ".nextflow.log.1").write_text("old log")

    actions = plan_cleanup(workdir, "tolId1", _FakeTracker())

    deleted = _actions_for("delete", actions)
    assert run_dir / "work" in deleted
    assert run_dir / ".nextflow" in deleted
    assert run_dir / ".nextflow.log" in deleted
    assert run_dir / ".nextflow.log.1" in deleted


def test_nextflow_scratch_in_old_run_dir_not_double_planned(tmp_path):
    """A work/ or .nextflow dir nested inside a non-kept (fully deleted) run dir
    must not also get its own delete action — it'll vanish with its parent, and
    a second delete attempt on an already-gone path would surface as a spurious
    error during execution."""
    workdir = tmp_path / "workdir"
    step_dir = workdir / "fastga"
    old_run = step_dir / "2026-01-01T00_00_00"
    new_run = step_dir / "2026-02-01T00_00_00"
    for run in (old_run, new_run):
        run.mkdir(parents=True)
    (old_run / "work" / "ab").mkdir(parents=True)
    (old_run / ".nextflow" / "cache").mkdir(parents=True)
    (old_run / ".nextflow.log").write_text("log")

    actions = plan_cleanup(workdir, "tolId1", _FakeTracker())

    deleted = _actions_for("delete", actions)
    assert old_run in deleted
    assert old_run / "work" not in deleted
    assert old_run / ".nextflow" not in deleted
    assert old_run / ".nextflow.log" not in deleted


def test_find_reference_kept_dir_truncate_and_delete(tmp_path):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "find_reference" / "run1"
    run_dir.mkdir(parents=True)

    reheader = run_dir / "GCA_123_reheader.fna"
    reheader.write_text("ACGT" * 100)

    empty_reheader = run_dir / "GCA_empty_reheader.fna"
    empty_reheader.write_text("")

    raw_ref = run_dir / "GCA_123_genomic.fna"
    raw_ref.write_text("raw reference data")

    idx_file = run_dir / "GCA_123.bps"
    idx_file.write_text("index")

    ktab_file = run_dir / ".GCA_123.ktab.1"
    ktab_file.write_text("x")

    actions = plan_cleanup(workdir, "tolId1", _FakeTracker())

    truncated = _actions_for("truncate", actions)
    deleted = _actions_for("delete", actions)

    assert truncated == [reheader]
    assert empty_reheader not in truncated
    assert empty_reheader not in deleted  # already empty — no-op, not cluttered into the plan
    assert raw_ref in deleted
    assert idx_file in deleted
    assert ktab_file in deleted  # handled once via the generic FastK pass


def test_pretext_to_asm_kept_dir_gzips_nonzero_fa_only(tmp_path):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "pretext_to_asm" / "run1"
    run_dir.mkdir(parents=True)

    curated = run_dir / "tolId1.hap1.primary.curated.fa"
    curated.write_text("ACGT" * 1000)

    empty_haplotigs = run_dir / "tolId1.all_haplotigs.curated.fa"
    empty_haplotigs.write_text("")

    actions = plan_cleanup(workdir, "tolId1", _FakeTracker())

    gzipped = _actions_for("gzip", actions)
    assert gzipped == [curated]
    assert empty_haplotigs not in gzipped
    assert not any(k == "delete" and p == empty_haplotigs for k, p in actions)


@patch("grit.core.cleanup._submit_bsub")
@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_submits_one_gzip_job_per_pretext_to_asm_dir(
    mock_registry_cls, mock_submit_bsub, tmp_path
):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "pretext_to_asm" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / "a.hap1.curated.fa").write_text("ACGT" * 10)
    (run_dir / "b.hap2.curated.fa").write_text("ACGT" * 10)

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]
    mock_submit_bsub.return_value = "12345"

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=False)

    mock_submit_bsub.assert_called_once()
    inner_cmd = mock_submit_bsub.call_args[0][0]
    assert inner_cmd == f"cd {run_dir} && pigz -p 8 a.hap1.curated.fa b.hap2.curated.fa"


@patch("grit.core.cleanup._submit_bsub")
@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_dry_run_does_not_submit_gzip_job(
    mock_registry_cls, mock_submit_bsub, tmp_path
):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "pretext_to_asm" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / "a.hap1.curated.fa").write_text("ACGT" * 10)

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=True)

    mock_submit_bsub.assert_not_called()


@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_passes_include_cleaned_to_done_tickets(mock_registry_cls, tmp_path):
    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = []

    run_cleanup(dry_run=True, include_cleaned=True)

    mock_registry.done_tickets.assert_called_once_with(limit=None, include_cleaned=True)


@patch("grit.core.cleanup._submit_bsub")
@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_marks_ticket_cleaned_up_when_actions_succeed(
    mock_registry_cls, mock_submit_bsub, tmp_path
):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "pretext_to_asm" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / "a.hap1.curated.fa").write_text("ACGT" * 10)

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]
    mock_submit_bsub.return_value = "12345"

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=False)

    mock_registry.mark_cleaned_up.assert_called_once_with("RC-1")


@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_marks_ticket_cleaned_up_when_nothing_to_clean(mock_registry_cls, tmp_path):
    workdir = tmp_path / "workdir"
    workdir.mkdir()

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=False)

    mock_registry.mark_cleaned_up.assert_called_once_with("RC-1")


@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_does_not_mark_cleaned_up_dry_run(mock_registry_cls, tmp_path):
    workdir = tmp_path / "workdir"
    workdir.mkdir()

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=True)

    mock_registry.mark_cleaned_up.assert_not_called()


@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_does_not_mark_cleaned_up_on_delete_error(mock_registry_cls, tmp_path):
    workdir = tmp_path / "workdir"
    run_dir = workdir / "hic_remapping" / "run1"
    run_dir.mkdir(parents=True)
    (run_dir / ".foo.ktab.1").write_text("x")

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]

    with (
        patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()),
        patch("pathlib.Path.unlink", side_effect=OSError("boom")),
    ):
        run_cleanup(dry_run=False)

    mock_registry.mark_cleaned_up.assert_not_called()


def test_cleanup_cmd_rejects_dry_run(monkeypatch, tmp_path):
    """`grit --dry-run cleanup` must refuse rather than scanning the real registry."""
    monkeypatch.setattr("grit.core.registry._DEFAULT_DIR", tmp_path)

    runner = CliRunner()
    result = runner.invoke(cli, ["--dry-run", "cleanup"])

    assert result.exit_code != 0
    assert "--dry-run is not supported" in plain(result.output)


@patch("grit.core.cleanup._submit_bsub")
@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_counts_an_untrackable_gzip_submission_as_an_error(
    mock_registry_cls, mock_submit_bsub, tmp_path
):
    from grit.utils.helpers import BsubSubmissionError

    workdirs = []
    for name in ("wd1", "wd2"):
        run_dir = tmp_path / name / "pretext_to_asm" / "run1"
        run_dir.mkdir(parents=True)
        (run_dir / "a.hap1.curated.fa").write_text("ACGT" * 10)
        workdirs.append(tmp_path / name)

    mock_registry = mock_registry_cls.return_value
    mock_registry.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdirs[0])},
        {"ticket_id": "RC-2", "tol_id": "tolId2", "workdir": str(workdirs[1])},
    ]
    mock_submit_bsub.side_effect = [BsubSubmissionError("no job id"), "12345"]

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=False)

    assert mock_submit_bsub.call_count == 2
    mock_registry.mark_cleaned_up.assert_called_once_with("RC-2")


def test_busco_kept_dir_drops_scratch_keeps_summaries(tmp_path):
    workdir = tmp_path / "workdir"
    old_run = workdir / "busco_curated" / "2026-01-01T00_00_00"
    run_dir = workdir / "busco_curated" / "2026-02-01T00_00_00"
    lineage = run_dir / "run_fungi_odb10"
    for d in ("hmmer_output", "miniprot_output", "busco_sequences", ".bbtools_output"):
        (lineage / d).mkdir(parents=True)
    (run_dir / "busco_downloads").mkdir()
    (run_dir / "logs").mkdir()
    old_run.mkdir()
    summary = run_dir / "short_summary.specific.fungi_odb10.busco_out.txt"
    summary.write_text("C:99%")
    (lineage / "full_table.tsv").write_text("x")

    deleted = _actions_for("delete", plan_cleanup(workdir, "tolId1", _FakeTracker()))

    assert old_run in deleted
    for p in (
        "busco_downloads",
        "logs",
        "run_fungi_odb10/hmmer_output",
        "run_fungi_odb10/miniprot_output",
        "run_fungi_odb10/busco_sequences",
        "run_fungi_odb10/.bbtools_output",
    ):
        assert run_dir / p in deleted
    assert summary not in deleted
    assert lineage not in deleted
    assert lineage / "full_table.tsv" not in deleted


def test_hic_remapping_hapN_keeps_only_its_latest_run(tmp_path):
    workdir = tmp_path / "workdir"
    old, new = workdir / "hic_remapping_hap3" / "run1", workdir / "hic_remapping_hap3" / "run2"
    old.mkdir(parents=True)
    new.mkdir(parents=True)

    deleted = _actions_for("delete", plan_cleanup(workdir, "tolId1", _FakeTracker()))

    assert old in deleted
    assert new not in deleted


def _tracker(tmp_path, workdir, records):
    """Return a RunTracker over *workdir* with *records* as its runs.jsonl."""
    (workdir / ".grit").mkdir(parents=True, exist_ok=True)
    (workdir / ".grit" / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    return RunTracker(workdir, registry=RegistryManager(registry_dir=tmp_path / "reg"))


def test_reopen_clears_cleaned_up(tmp_path):
    reg = RegistryManager(registry_dir=tmp_path)
    reg.add_ticket("RC-1", "tol1", "species", tmp_path / "work")
    reg.mark_done("RC-1")
    reg.mark_cleaned_up("RC-1")

    reg.update_status("RC-1", "in_curation")
    reg.mark_done("RC-1")

    assert "cleaned_up" not in reg.find_ticket("RC-1")
    assert [t["ticket_id"] for t in reg.done_tickets(limit=None)] == ["RC-1"]


def test_kept_dir_skips_started_and_untracked_runs(tmp_path):
    workdir = tmp_path / "workdir"
    failed, started, untracked = (workdir / "fastga" / n for n in ("r1", "r2", "r3"))
    for d in (failed, started, untracked):
        d.mkdir(parents=True)
    tracker = _tracker(
        tmp_path,
        workdir,
        [
            {"step": "fastga", "status": "started", "run_dir": str(failed)},
            {"step": "fastga", "status": "failed", "run_dir": str(failed)},
            {"step": "fastga", "status": "started", "run_dir": str(started)},
            {"step": "fastga", "status": "untracked", "run_dir": str(untracked)},
        ],
    )

    deleted = _actions_for("delete", plan_cleanup(workdir, "tolId1", tracker))

    assert failed not in deleted
    assert started in deleted
    assert untracked in deleted


def test_fastga_db_files_in_kept_dir_are_deleted(tmp_path):
    run_dir = tmp_path / "workdir" / "pretext_to_asm" / "run1"
    run_dir.mkdir(parents=True)
    db = [run_dir / n for n in (".tolId1.hap1.bps", "tolId1.hap1.gix", "tolId1.hap1.1gdb")]
    for f in db:
        f.write_text("x")

    deleted = _actions_for("delete", plan_cleanup(tmp_path / "workdir", "tolId1", _FakeTracker()))

    assert all(f in deleted for f in db)


@pytest.mark.parametrize(
    "step",
    [
        "microchromosome_second_shot",
        "microchromosome_combine",
        "pretext_to_asm_recurate",
        "pretext_to_asm_recurate_hap2",
        "blast_contaminants",
        "rename_and_orient_hap2",
    ],
)
def test_more_steps_keep_only_latest_run(tmp_path, step):
    workdir = tmp_path / "workdir"
    old, new = workdir / step / "run1", workdir / step / "run2"
    old.mkdir(parents=True)
    new.mkdir(parents=True)

    deleted = _actions_for("delete", plan_cleanup(workdir, "tolId1", _FakeTracker()))

    assert old in deleted
    assert new not in deleted


def test_fastga_kept_dir_drops_intermediates_and_gzips_paf(tmp_path):
    run_dir = tmp_path / "workdir" / "fastga" / "run1"
    (run_dir / "tmp").mkdir(parents=True)
    (run_dir / "tmp2").mkdir()
    paf = run_dir / "tolId1_vs_ref_FastGA.paf"
    for n in (
        paf.name,
        "tolId1_vs_ref_FastGA_add_NM.paf",
        "tolId1_vs_ref_FastGA_add_NM.delta",
        "tolId1_vs_ref_FastGA_add_NM.coords",
        "tolId1_vs_ref_FastGA_add_NM.coords.idx",
        "tolId1_vs_ref_FastGA_add_NM.uniqueAnchorFiltered_l10000.delta.gz",
        "tolId1_vs_ref.1aln",
        "tolId1.idx",
        "tolId1_vs_ref_FastGA.alignments_overview.pdf",
    ):
        (run_dir / n).write_text("x")

    actions = plan_cleanup(tmp_path / "workdir", "tolId1", _FakeTracker())

    assert _actions_for("gzip", actions) == [paf]
    assert sorted(p.name for p in _actions_for("delete", actions)) == [
        "tmp",
        "tmp2",
        "tolId1_vs_ref.1aln",
        "tolId1_vs_ref_FastGA_add_NM.delta",
        "tolId1_vs_ref_FastGA_add_NM.paf",
    ]


@patch("grit.core.cleanup._submit_bsub", return_value="12345")
@patch("grit.core.cleanup.RegistryManager")
def test_run_cleanup_gzips_exactly_the_planned_files_per_dir(
    mock_registry_cls, mock_submit_bsub, tmp_path
):
    workdir = tmp_path / "work dir"
    ptoa = workdir / "pretext_to_asm" / "run1"
    fastga = workdir / "fastga" / "run1"
    ptoa.mkdir(parents=True)
    fastga.mkdir(parents=True)
    (ptoa / "a.hap1.curated.fa").write_text("ACGT")
    (fastga / "a_FastGA.paf").write_text("x")
    (fastga / "notes.txt").write_text("x")
    mock_registry_cls.return_value.done_tickets.return_value = [
        {"ticket_id": "RC-1", "tol_id": "tolId1", "workdir": str(workdir)}
    ]

    with patch("grit.core.cleanup.RunTracker", return_value=_FakeTracker()):
        run_cleanup(dry_run=False)

    cmds = sorted(c[0][0] for c in mock_submit_bsub.call_args_list)
    assert cmds == [
        f"cd '{fastga}' && pigz -p 8 a_FastGA.paf",
        f"cd '{ptoa}' && pigz -p 8 a.hap1.curated.fa",
    ]


def test_busco_out_layout_scratch_is_deleted(tmp_path):
    run_dir = tmp_path / "workdir" / "busco_synteny" / "run1"
    lineage = run_dir / "busco_out" / "run_lineage"
    (lineage / "miniprot_output").mkdir(parents=True)
    (lineage / "full_table.tsv").write_text("x")

    deleted = _actions_for("delete", plan_cleanup(tmp_path / "workdir", "tolId1", _FakeTracker()))

    assert lineage / "miniprot_output" in deleted
    assert lineage / "full_table.tsv" not in deleted
