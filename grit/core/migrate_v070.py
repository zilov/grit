"""One-off v0.7.0 migration: move registry step history into each workdir's runs.jsonl.

Delete this module, its test and RunTracker's ``_check_migrated`` guard in the next minor release.
"""

from __future__ import annotations

import getpass
import json
from datetime import datetime
from pathlib import Path

import click

from grit.core.registry import RegistryManager
from grit.core.run_tracker import RUNS_FILE, append_record, read_records

_KEY = ("step", "run_dir", "status", "timestamp", "job_id")


def _key(record: dict) -> tuple:
    return tuple(record.get(k) for k in _KEY)


def _done_at(steps: list[dict]) -> str | None:
    """The last step's timestamp in done_at's format, or None if unparseable."""
    try:
        ts = datetime.strptime(steps[-1].get("timestamp", ""), "%Y-%m-%dT%H_%M_%S")
    except ValueError:
        return None
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def migrate(reg: RegistryManager) -> None:
    """Move every ticket's registry ``steps`` to its workdir and/or archive; print a summary."""
    if not reg.registry_path.exists():
        return
    size_before = reg.registry_path.stat().st_size
    tickets = reg._load()
    user = getpass.getuser()
    to_workdir = archive_only = 0
    left: list[str] = []
    for t in tickets:
        steps = t.get("steps")
        if not steps:
            continue
        done = t.get("status") == "done"
        archive = reg.archive_path(t["ticket_id"])
        runs = Path(t["workdir"]) / ".grit" / RUNS_FILE
        try:
            if runs.parent.parent.is_dir():
                runs.parent.mkdir(exist_ok=True)
                seen = {_key(r) for r in read_records(runs)}
                for r in steps:
                    if _key(r) not in seen:
                        append_record(runs, {**r, "user": user})
                text = runs.read_text() if done else None
                to_workdir += 1
            else:
                text = "".join(json.dumps({**r, "user": user}) + "\n" for r in steps)
                archive_only += 1
            if text is not None:
                archive.parent.mkdir(parents=True, exist_ok=True)
                reg._atomic_write(archive, text)
        except OSError as exc:
            click.echo(f"  {t['ticket_id']}: cannot write {runs.parent} ({exc}); left in registry")
            left.append(t["ticket_id"])
            continue
        if done and not t.get("done_at") and (done_at := _done_at(steps)):
            t["done_at"] = done_at
        del t["steps"]
    if to_workdir + archive_only == 0 and not left:
        return
    reg._save(tickets)
    click.echo(
        f"Step history: {to_workdir + archive_only} tickets migrated "
        f"({to_workdir} to workdir, {archive_only} archive only), {len(left)} left in registry"
        + (f" ({', '.join(left)})" if left else "")
    )
    size_after = reg.registry_path.stat().st_size
    click.echo(f"Registry {size_before / 1e6:.2f} MB → {size_after / 1e6:.2f} MB")
