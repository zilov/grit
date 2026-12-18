"""v0.7.0 migration of registry step history; delete with grit/core/migrate_v070.py."""

import getpass
import json
from pathlib import Path

from grit.core.migrate_v070 import migrate
from grit.core.registry import RegistryManager
from grit.core.run_tracker import RUNS_FILE, RunTracker


def _steps(wd, n):
    return [
        {
            "step": "qv",
            "timestamp": f"2026-0{i + 1}-01T10_00_00",
            "status": "success",
            "run_dir": str(wd / "qv" / str(i)),
            "job_id": str(i),
        }
        for i in range(n)
    ]


def _registry(tmp_path):
    reg = RegistryManager(registry_dir=tmp_path / "reg")
    active, done, gone = tmp_path / "active", tmp_path / "done", tmp_path / "gone"
    active.mkdir()
    done.mkdir()
    tickets = [
        {
            "ticket_id": "RC-1",
            "workdir": str(active),
            "status": "in_curation",
            "steps": _steps(active, 2),
        },
        {"ticket_id": "RC-2", "workdir": str(done), "status": "done", "steps": _steps(done, 3)},
        {"ticket_id": "RC-3", "workdir": str(gone), "status": "done", "steps": _steps(gone, 1)},
    ]
    reg.dir.mkdir()
    reg.registry_path.write_text(json.dumps(tickets))
    return reg, tickets


def _history(reg, ticket):
    return [
        {k: v for k, v in r.items() if k != "user"}
        for r in RunTracker(Path(ticket["workdir"]), registry=reg).history()
    ]


def test_migration_moves_history_out_of_the_registry(tmp_path, capsys):
    reg, before = _registry(tmp_path)
    # one record already migrated by an earlier, interrupted run
    (tmp_path / "active" / ".grit").mkdir()
    (tmp_path / "active" / ".grit" / RUNS_FILE).write_text(json.dumps(before[0]["steps"][0]) + "\n")

    migrate(reg)

    after = {t["ticket_id"]: t for t in reg._load()}
    assert all("steps" not in t for t in after.values())
    assert "RC-1" not in [p.stem for p in (reg.dir / "history").glob("*")]
    assert reg.archive_path("RC-2").exists() and reg.archive_path("RC-3").exists()
    assert after["RC-2"]["done_at"] == "2026-03-01T10:00:00Z"
    assert "done_at" not in after["RC-1"]
    for t in before:
        assert _history(reg, t) == t["steps"]
    assert RunTracker(tmp_path / "done", registry=reg).history()[0]["user"] == getpass.getuser()
    assert "3 tickets migrated (2 to workdir, 1 archive only), 0 left" in capsys.readouterr().out

    registry_text = reg.registry_path.read_text()
    migrate(reg)
    assert reg.registry_path.read_text() == registry_text
    assert len(RunTracker(tmp_path / "active", registry=reg).history()) == 2


def test_an_unwritable_workdir_keeps_its_steps(tmp_path, capsys):
    reg, _ = _registry(tmp_path)
    (tmp_path / "active").chmod(0o555)
    try:
        migrate(reg)
    finally:
        (tmp_path / "active").chmod(0o755)

    after = {t["ticket_id"]: t for t in reg._load()}
    assert len(after["RC-1"]["steps"]) == 2
    assert "steps" not in after["RC-2"]
    assert "1 left in registry (RC-1)" in capsys.readouterr().out
