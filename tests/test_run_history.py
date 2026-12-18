"""Step history in <workdir>/.grit/runs.jsonl: append, read, guard, archive."""

import getpass
import multiprocessing
import os
import stat

import click
import pytest

from grit.core.registry import RegistryManager
from grit.core.run_tracker import RUNS_FILE, RunTracker, append_record
from grit.core.status import _last_ticket_timestamp


@pytest.fixture
def reg(tmp_path):
    return RegistryManager(registry_dir=tmp_path / "reg")


@pytest.fixture
def workdir(tmp_path, reg):
    wd = tmp_path / "wd"
    wd.mkdir()
    reg.add_ticket("RC-1", "xbTest1", "species", wd)
    return wd


def _finish_many(workdir, reg_dir, worker):
    tracker = RunTracker(workdir, registry=RegistryManager(registry_dir=reg_dir))
    for i in range(20):
        tracker.finish("qv", workdir / f"w{worker}" / str(i), "success")


def test_concurrent_writers_lose_no_record(workdir, reg):
    ctx = multiprocessing.get_context("fork")
    procs = [ctx.Process(target=_finish_many, args=(workdir, reg.dir, w)) for w in range(8)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()

    records = RunTracker(workdir, registry=reg).history()
    assert len(records) == 160
    for w in range(8):
        mine = [r["run_dir"] for r in records if f"/w{w}/" in r["run_dir"]]
        assert mine == [str(workdir / f"w{w}" / str(i)) for i in range(20)]


def test_partial_and_garbage_lines(workdir, reg, caplog):
    runs = workdir / ".grit" / RUNS_FILE
    runs.parent.mkdir()
    runs.write_bytes(b'{"step": "a"}\nnot json\n{"step": "b"}\n{"step": "c"')
    tracker = RunTracker(workdir, registry=reg)

    assert [r["step"] for r in tracker.history()] == ["a", "b"]
    assert "unreadable" in caplog.text

    with runs.open("ab") as fh:
        fh.write(b"}\n")
    assert [r["step"] for r in tracker.history()] == ["a", "b", "c"]


def test_a_record_appended_later_is_seen(workdir, reg):
    tracker = RunTracker(workdir, registry=reg)
    tracker.finish("qv", workdir / "r1", "success")
    assert len(tracker.history()) == 1

    append_record(workdir / ".grit" / RUNS_FILE, {"step": "qv", "status": "failed"})
    assert [r["status"] for r in tracker.history()] == ["success", "failed"]


def test_a_replaced_file_is_reread(workdir, reg):
    tracker = RunTracker(workdir, registry=reg)
    tracker.finish("qv", workdir / "r1", "success")
    tracker.finish("qv", workdir / "r2", "success")
    assert len(tracker.history()) == 2

    (workdir / ".grit" / RUNS_FILE).unlink()
    tracker.finish("qv", workdir / "r3", "failed")
    assert [r["status"] for r in tracker.history()] == ["failed"]


def test_records_carry_user_and_version_and_file_is_group_writable(workdir, reg):
    old = os.umask(0o022)
    try:
        RunTracker(workdir, registry=reg).start("qv", "RC-1", "xbTest1")
    finally:
        os.umask(old)

    record = RunTracker(workdir, registry=reg).history()[0]
    assert record["user"] == getpass.getuser()
    assert record["grit_version"]
    assert stat.S_IMODE((workdir / ".grit" / RUNS_FILE).stat().st_mode) == 0o660


def test_unmigrated_registry_steps_raise(workdir, reg):
    tickets = reg._load()
    tickets[0]["steps"] = [{"step": "qv", "status": "success"}]
    reg._save(tickets)

    with pytest.raises(click.ClickException, match="grit init"):
        RunTracker(workdir, registry=reg).history()


def test_done_archives_history_and_delete_removes_it(workdir, reg):
    tracker = RunTracker(workdir, registry=reg)
    tracker.finish("qv", workdir / "r1", "success")
    before = tracker.history()

    reg.mark_done("RC-1")

    assert reg.archive_path("RC-1").exists()
    assert reg.find_ticket("RC-1")["done_at"]
    (workdir / ".grit" / RUNS_FILE).unlink()
    assert RunTracker(workdir, registry=reg).history() == before

    reg.delete_ticket("RC-1")
    assert not reg.archive_path("RC-1").exists()


def test_last_ticket_timestamp_prefers_done_at():
    ticket = {"added_at": "2026-01-01T00:00:00Z", "done_at": "2026-03-01T00:00:00Z"}
    assert _last_ticket_timestamp(ticket).month == 3
    assert _last_ticket_timestamp({"added_at": "2026-01-01T00:00:00Z"}).month == 1
