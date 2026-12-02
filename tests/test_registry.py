"""Tests for RegistryManager."""

import json
import os
from pathlib import Path

import pytest

from grit.core.registry import (
    SNAPSHOT_RETENTION,
    RegistryError,
    RegistryManager,
    dry_run_root,
)
from grit.core.run_tracker import RunTracker
from tests.conftest import seed_step, steps_of


@pytest.fixture
def reg(tmp_path):
    return RegistryManager(registry_dir=tmp_path)


def test_add_ticket_creates_registry(reg, tmp_path):
    reg.add_ticket("RC-1234", "sDipInt39", "Dipturus intermedius", Path("/work/sDipInt39"))
    tickets = reg.all_tickets()
    assert len(tickets) == 1
    t = tickets[0]
    assert t["ticket_id"] == "RC-1234"
    assert t["tol_id"] == "sDipInt39"
    assert t["status"] == "in_curation"
    assert "added_at" in t


def test_add_ticket_idempotent(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "Dipturus intermedius", Path("/work"))
    reg.add_ticket("RC-1234", "sDipInt39", "Dipturus intermedius", Path("/work"))
    assert len(reg.all_tickets()) == 1


def test_add_ticket_updates_status(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"), status="in_curation")
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"), status="post_curation")
    t = reg.all_tickets()[0]
    assert t["status"] == "post_curation"


def test_update_status(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.update_status("RC-1234", "remapping")
    t = reg.all_tickets()[0]
    assert t["status"] == "remapping"


def test_update_status_missing_ticket_warns(reg, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        reg.update_status("MISSING", "remapping")
    assert "not found" in caplog.text


def test_mark_done_moves_to_done(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.mark_done("RC-1234")

    assert len(reg.all_tickets()) == 0
    done = reg.done_tickets()
    assert len(done) == 1
    assert done[0]["ticket_id"] == "RC-1234"
    assert done[0]["status"] == "done"


def test_mark_done_missing_ticket_warns(reg, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        reg.mark_done("MISSING")
    assert "not found" in caplog.text


def test_delete_ticket_removes_and_returns_entry(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    removed = reg.delete_ticket("RC-1234")

    assert removed is not None
    assert removed["ticket_id"] == "RC-1234"
    assert reg.find_ticket("RC-1234") is None
    assert reg.all_tickets() == []


def test_delete_ticket_missing_returns_none_and_leaves_registry_untouched(reg, caplog):
    import logging

    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    before = reg._load()

    with caplog.at_level(logging.WARNING):
        removed = reg.delete_ticket("MISSING")

    assert removed is None
    assert "not found" in caplog.text
    assert reg._load() == before


def test_done_tickets_limit(reg):
    for i in range(10):
        reg.add_ticket(f"RC-{i:04d}", f"tol{i}", "species", Path(f"/work/{i}"))
        reg.mark_done(f"RC-{i:04d}")

    done = reg.done_tickets(limit=3)
    assert len(done) == 3


def test_append_step_and_get_steps(reg, tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    reg.add_ticket("RC-1234", "xbTest1", "species", workdir)

    record = {
        "step": "pretext_to_asm",
        "timestamp": "2026-07-01T10_00_00",
        "status": "success",
        "run_dir": str(workdir / "pretext_to_asm" / "2026-07-01T10_00_00"),
        "job_id": None,
        "outputs": {"hap1_fa": "/path/to/hap1.fa"},
    }
    seed_step(workdir, record)

    steps = steps_of(workdir)
    assert len(steps) == 1
    assert steps[0]["step"] == "pretext_to_asm"
    assert steps[0]["outputs"]["hap1_fa"] == "/path/to/hap1.fa"


def test_get_steps_filtered_by_name(reg, tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    reg.add_ticket("RC-1234", "xbTest1", "species", workdir)

    seed_step(workdir, {"step": "setup_curation", "status": "success"})
    seed_step(workdir, {"step": "pretext_to_asm", "status": "success"})

    assert len(steps_of(workdir, "setup_curation")) == 1
    assert len(steps_of(workdir, "pretext_to_asm")) == 1
    assert len(steps_of(workdir)) == 2


def test_get_steps_unknown_workdir(reg, tmp_path):
    assert steps_of(tmp_path / "nonexistent") == []


def test_finish_for_a_missing_workdir_warns_and_writes_nothing(reg, tmp_path, caplog):
    import logging

    missing = tmp_path / "nonexistent"
    with caplog.at_level(logging.WARNING):
        RunTracker(missing, registry=reg).finish("qv", missing / "run", "failed")
    assert "No workdir" in caplog.text
    assert not missing.exists()


def test_record_job_appends_a_started_record_with_the_job_id(reg, tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    reg.add_ticket("RC-1234", "xbTest1", "species", workdir)

    run_dir = workdir / "qv" / "2026-07-01T10_00_00"
    seed_step(
        workdir,
        {
            "step": "qv",
            "timestamp": "2026-07-01T10_00_00",
            "status": "started",
            "run_dir": str(run_dir),
            "job_id": None,
        },
    )

    RunTracker(workdir, registry=reg).record_job("qv", run_dir, "99999")

    steps = steps_of(workdir, "qv")
    assert [(s["status"], s["job_id"]) for s in steps] == [("started", None), ("started", "99999")]


def test_refresh_statuses_reads_from_steps_array(reg, tmp_path):
    """refresh_statuses re-derives status from the registry steps array."""
    workdir = tmp_path / "work"
    workdir.mkdir()
    reg.add_ticket("RC-1234", "xbTest1", "species", workdir)

    seed_step(
        workdir,
        {
            "step": "pretext_to_asm",
            "timestamp": "2026-07-01T10_00_00",
            "status": "success",
            "run_dir": str(workdir / "pretext_to_asm" / "2026-07-01T10_00_00"),
        },
    )

    reg.refresh_statuses()

    t = reg.all_tickets()[0]
    assert t["status"] == "post_curation"


def test_add_ticket_stores_hap_prefixes(reg):
    """add_ticket stores hap1_prefix and hap2_prefix in the registry record."""
    reg.add_ticket(
        "RC-5678",
        "xbTest2",
        "Test species",
        Path("/work/xbTest2"),
        hap1_prefix="primary",
        hap2_prefix="alternate",
    )
    t = reg.find_ticket("RC-5678")
    assert t is not None
    assert t["hap1_prefix"] == "primary"
    assert t["hap2_prefix"] == "alternate"


def test_add_ticket_hap_prefix_defaults(reg):
    """add_ticket defaults hap prefixes to hap1/hap2 when not supplied."""
    reg.add_ticket("RC-0001", "xbTest3", "species", Path("/work/xbTest3"))
    t = reg.find_ticket("RC-0001")
    assert t["hap1_prefix"] == "hap1"
    assert t["hap2_prefix"] == "hap2"


def test_add_ticket_updates_hap_prefixes(reg):
    """Calling add_ticket again updates hap prefixes on the existing record."""
    reg.add_ticket(
        "RC-9999", "xbTest4", "species", Path("/work"), hap1_prefix="hap1", hap2_prefix="hap2"
    )
    reg.add_ticket(
        "RC-9999",
        "xbTest4",
        "species",
        Path("/work"),
        hap1_prefix="paternal",
        hap2_prefix="maternal",
    )
    t = reg.find_ticket("RC-9999")
    assert t["hap1_prefix"] == "paternal"
    assert t["hap2_prefix"] == "maternal"


def test_find_ticket_by_workdir(reg, tmp_path):
    """find_ticket_by_workdir returns the ticket matching the given workdir."""
    workdir_a = tmp_path / "sDipInt39"
    workdir_b = tmp_path / "xbOther1"
    reg.add_ticket("RC-1234", "sDipInt39", "Dipturus intermedius", workdir_a)
    reg.add_ticket("RC-5678", "xbOther1", "Other species", workdir_b)

    found = reg.find_ticket_by_workdir(workdir_a)
    assert found is not None
    assert found["ticket_id"] == "RC-1234"


def test_find_ticket_by_workdir_not_found(reg, tmp_path):
    """find_ticket_by_workdir returns None when no ticket matches."""
    assert reg.find_ticket_by_workdir(tmp_path / "nonexistent") is None


def test_mark_cleaned_up_sets_flag(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.mark_done("RC-1234")
    reg.mark_cleaned_up("RC-1234")

    t = reg.find_ticket("RC-1234")
    assert t["cleaned_up"] is True


def test_mark_cleaned_up_missing_ticket_warns(reg, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        reg.mark_cleaned_up("MISSING")
    assert "not found" in caplog.text


def test_done_tickets_excludes_cleaned_by_default(reg):
    reg.add_ticket("RC-1", "tol1", "species", Path("/work/1"))
    reg.mark_done("RC-1")
    reg.add_ticket("RC-2", "tol2", "species", Path("/work/2"))
    reg.mark_done("RC-2")
    reg.mark_cleaned_up("RC-2")

    done = reg.done_tickets(limit=None)
    assert [t["ticket_id"] for t in done] == ["RC-1"]


def test_done_tickets_include_cleaned_returns_all(reg):
    reg.add_ticket("RC-1", "tol1", "species", Path("/work/1"))
    reg.mark_done("RC-1")
    reg.add_ticket("RC-2", "tol2", "species", Path("/work/2"))
    reg.mark_done("RC-2")
    reg.mark_cleaned_up("RC-2")

    done = reg.done_tickets(limit=None, include_cleaned=True)
    assert {t["ticket_id"] for t in done} == {"RC-1", "RC-2"}


def test_dry_run_root_is_isolated_subdir_of_home():
    root = dry_run_root()
    assert root == Path.home() / ".grit" / "dry_run"
    assert root != Path.home() / ".grit"


# ----------------------------------------------------------------------
# Fail-closed loading (CORR-01)
# ----------------------------------------------------------------------


def test_missing_registry_reads_as_empty(reg):
    assert reg.all_tickets() == []


def test_unreadable_registry_raises_instead_of_reading_as_empty(reg):
    reg.registry_path.write_text("{ this is not json")
    with pytest.raises(RegistryError):
        reg.all_tickets()


def test_unreadable_registry_is_not_overwritten_by_the_next_write(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.registry_path.write_text("{ truncated")

    with pytest.raises(RegistryError):
        reg.add_ticket("RC-9999", "sOther1", "species", Path("/work2"))

    assert reg.registry_path.read_text() == "{ truncated"


def test_unreadable_registry_error_names_the_backup_to_restore_from(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.add_ticket("RC-5678", "sOther1", "species", Path("/work2"))
    reg.registry_path.write_text("{ truncated")

    with pytest.raises(RegistryError) as exc:
        reg.all_tickets()

    assert str(reg.backup_path) in str(exc.value)


# ----------------------------------------------------------------------
# Backups
# ----------------------------------------------------------------------


def test_save_copies_the_previous_version_to_the_backup(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.add_ticket("RC-5678", "sOther1", "species", Path("/work2"))

    backed_up = json.loads(reg.backup_path.read_text())
    assert [t["ticket_id"] for t in backed_up] == ["RC-1234"]


def test_first_save_of_the_day_keeps_a_dated_snapshot(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.add_ticket("RC-5678", "sOther1", "species", Path("/work2"))

    snapshots = sorted(reg.dir.glob("grit_registry.2*.json"))
    assert len(snapshots) == 1
    assert [t["ticket_id"] for t in json.loads(snapshots[0].read_text())] == ["RC-1234"]


def test_dated_snapshot_is_not_overwritten_later_the_same_day(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.add_ticket("RC-5678", "sOther1", "species", Path("/work2"))
    reg.add_ticket("RC-9999", "sThird1", "species", Path("/work3"))

    snapshots = sorted(reg.dir.glob("grit_registry.2*.json"))
    assert len(snapshots) == 1
    assert [t["ticket_id"] for t in json.loads(snapshots[0].read_text())] == ["RC-1234"]


def test_dated_snapshots_are_pruned_to_the_retention_window(reg):
    for day in range(1, 12):
        (reg.dir / f"grit_registry.2020-01-{day:02d}.json").write_text("[]")
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.add_ticket("RC-5678", "sOther1", "species", Path("/work2"))

    snapshots = sorted(p.name for p in reg.dir.glob("grit_registry.2*.json"))
    assert len(snapshots) == SNAPSHOT_RETENTION
    assert "grit_registry.2020-01-01.json" not in snapshots


# ----------------------------------------------------------------------
# Write safety (CORR-02 interim mitigation, SEC-03)
# ----------------------------------------------------------------------


def test_temp_file_is_not_a_path_shared_between_writers(reg, monkeypatch):
    seen = []
    monkeypatch.setattr(os, "replace", lambda src, dst: seen.append(Path(src)))

    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))

    assert seen, "expected _save to install the registry via os.replace"
    for src in seen:
        assert src.name != "grit_registry.tmp"
        assert str(os.getpid()) in src.name


def test_failed_install_leaves_no_orphan_temp_file(reg, monkeypatch):
    def boom(src, dst):
        raise OSError("no space left on device")

    monkeypatch.setattr(os, "replace", boom)

    with pytest.raises(OSError):
        reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))

    assert list(reg.dir.glob("*.tmp*")) == []


def test_registry_and_backups_are_written_user_only(reg):
    reg.add_ticket("RC-1234", "sDipInt39", "species", Path("/work"))
    reg.add_ticket("RC-5678", "sOther1", "species", Path("/work2"))

    written = [reg.registry_path, reg.backup_path, *reg.dir.glob("grit_registry.2*.json")]
    for path in written:
        assert path.stat().st_mode & 0o777 == 0o600, path


# ----------------------------------------------------------------------
# bjobs reconciliation (CORR-04): 'gone' is only evidence on the job's own cluster
# ----------------------------------------------------------------------


def _pending_hic_ticket(reg, tmp_path, *, cluster):
    """Register a ticket with one in-flight hic_remapping run and return its run_dir."""
    workdir = tmp_path / "work"
    run_dir = workdir / "hic_remapping" / "2026-09-22T14_15_05_hap1"
    run_dir.mkdir(parents=True)
    reg.add_ticket("RC-4949", "fKreAnd1", "Krefftichthys anderssoni", workdir)
    seed_step(
        workdir,
        {
            "step": "hic_remapping",
            "timestamp": "2026-09-22T14_15_05",
            "status": "started",
            "ticket_id": "RC-4949",
            "tol_id": "fKreAnd1",
            "run_dir": str(run_dir),
            "job_id": "753394",
            "cluster": cluster,
        },
    )
    return workdir, run_dir


def _latest_hic_status(reg, workdir):
    return steps_of(workdir, "hic_remapping")[-1]["status"]


@pytest.fixture
def bjobs_says_gone(monkeypatch):
    monkeypatch.setattr(
        "grit.utils.helpers._check_bjobs", lambda job_ids: dict.fromkeys(job_ids, "gone")
    )
    monkeypatch.setattr("grit.utils.helpers.lsf_cluster", lambda: "farm22")


def test_gone_job_from_another_cluster_is_not_marked_failed(reg, tmp_path, bjobs_says_gone):
    """A tol22 job queried from farm22 reads as 'not found' — that is not a failure."""
    workdir, _ = _pending_hic_ticket(reg, tmp_path, cluster="tol22")

    reg.refresh_statuses()

    assert _latest_hic_status(reg, workdir) == "started"


def test_gone_job_on_its_own_cluster_is_marked_failed(reg, tmp_path, bjobs_says_gone):
    workdir, _ = _pending_hic_ticket(reg, tmp_path, cluster="farm22")

    reg.refresh_statuses()

    assert _latest_hic_status(reg, workdir) == "failed"


def test_gone_job_without_a_recorded_cluster_is_not_marked_failed(reg, tmp_path, bjobs_says_gone):
    """Records written before the cluster was tracked stay recoverable."""
    workdir, _ = _pending_hic_ticket(reg, tmp_path, cluster=None)

    reg.refresh_statuses()

    assert _latest_hic_status(reg, workdir) == "started"


def test_gone_job_with_outputs_succeeds_from_any_cluster(reg, tmp_path, bjobs_says_gone):
    """Files on disk prove completion regardless of which cluster was queried."""
    workdir, run_dir = _pending_hic_ticket(reg, tmp_path, cluster="tol22")
    maps = run_dir / "pretext_maps_processed"
    maps.mkdir()
    (maps / "fKreAnd1.hap1_normal.pretext").touch()
    (maps / "fKreAnd1.hap1_hr.pretext").touch()

    reg.refresh_statuses()

    record = steps_of(workdir, "hic_remapping")[-1]
    assert record["status"] == "success"
    assert record["outputs"]["hap1_normal_pretext"].endswith("fKreAnd1.hap1_normal.pretext")


def test_unreachable_lsf_leaves_pending_jobs_alone(reg, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "grit.utils.helpers._check_bjobs", lambda job_ids: dict.fromkeys(job_ids, "unknown")
    )
    monkeypatch.setattr("grit.utils.helpers.lsf_cluster", lambda: "farm22")
    workdir, _ = _pending_hic_ticket(reg, tmp_path, cluster="farm22")

    reg.refresh_statuses()

    assert _latest_hic_status(reg, workdir) == "started"


def test_hr_pretext_alone_does_not_complete_the_run(reg, tmp_path, bjobs_says_gone):
    """*hr.pretext can land before *normal.pretext, which is the map finalize-qc needs."""
    workdir, run_dir = _pending_hic_ticket(reg, tmp_path, cluster="farm22")
    maps = run_dir / "pretext_maps_processed"
    maps.mkdir()
    (maps / "fKreAnd1.hap1_hr.pretext").touch()

    reg.refresh_statuses()

    assert _latest_hic_status(reg, workdir) == "started"


@pytest.fixture
def bjobs_says_done(monkeypatch):
    monkeypatch.setattr(
        "grit.utils.helpers._check_bjobs", lambda job_ids: dict.fromkeys(job_ids, "DONE")
    )
    monkeypatch.setattr("grit.utils.helpers.lsf_cluster", lambda: "tol22")


def test_done_job_with_outputs_succeeds_in_the_sweep(reg, tmp_path, bjobs_says_done):
    """DONE resolves before `status -t` reads canonical files, not only in its table."""
    workdir, run_dir = _pending_hic_ticket(reg, tmp_path, cluster="tol22")
    maps = run_dir / "pretext_maps_processed"
    maps.mkdir()
    (maps / "fKreAnd1.hap1_normal.pretext").touch()

    reg.refresh_statuses()

    record = steps_of(workdir, "hic_remapping")[-1]
    assert record["status"] == "success"
    assert record["outputs"]["hap1_normal_pretext"].endswith("fKreAnd1.hap1_normal.pretext")


def test_done_job_without_outputs_is_not_marked_failed(reg, tmp_path, bjobs_says_done):
    workdir, _ = _pending_hic_ticket(reg, tmp_path, cluster="tol22")

    reg.refresh_statuses()

    assert _latest_hic_status(reg, workdir) == "started"


@pytest.mark.parametrize("has_output", [True, False])
def test_gone_job_of_a_step_without_output_specs_is_left_started(
    reg, tmp_path, bjobs_says_gone, has_output
):
    """haplotig_files has a manifest but no _OUTPUT_SPECS: the sweep never resolves it."""
    workdir = tmp_path / "work"
    run_dir = workdir / "haplotig_files" / "2026-09-22T14_15_05"
    run_dir.mkdir(parents=True)
    if has_output:
        (run_dir / "fKreAnd1.1.haplotigs.fa").touch()
    reg.add_ticket("RC-4949", "fKreAnd1", "Krefftichthys anderssoni", workdir)
    seed_step(
        workdir,
        {
            "step": "haplotig_files",
            "timestamp": "2026-09-22T14_15_05",
            "status": "started",
            "ticket_id": "RC-4949",
            "tol_id": "fKreAnd1",
            "run_dir": str(run_dir),
            "job_id": "753394",
            "cluster": "farm22",
        },
    )

    reg.refresh_statuses()

    assert steps_of(workdir, "haplotig_files")[-1]["status"] == "started"
