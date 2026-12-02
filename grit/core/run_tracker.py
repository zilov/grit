"""
RunTracker — per-ticket execution log and timestamped run-directory manager.

Storage layout:
    {workdir}/
        <step>/
            <ISO-timestamp>/    ← run_dir for repeatable steps
        .grit/
            runs.jsonl          ← step history, one JSON record per line
            <step>/
                <timestamp>.log ← per-run stdout/stderr capture

Step history is append-only: every record is one ``write()`` of a whole line
with ``O_APPEND``, which lustre serialises across clients, so bsub epilogues on
compute nodes and the curator on the login node never need a lock. Once a
ticket is done its history is archived to ``~/.grit/history/<ticket>.jsonl``
and read from there when the workdir is gone. Non-repeatable steps (setup,
haplotig_files, …) still log history the same way; their output files stay in
workdir/ or the parent step's run_dir.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

import click

if TYPE_CHECKING:
    from grit.core.registry import RegistryManager

log = logging.getLogger(__name__)

RUNS_FILE = "runs.jsonl"

# ponytail: module-level cache, safe only because the file is append-only
_tail: dict[Path, tuple[int, int, list[dict]]] = {}  # path -> (inode, offset, records)


def _parse(line: bytes) -> dict | None:
    """Return the record on *line*, or None (with a warning) if it isn't JSON."""
    try:
        return json.loads(line)
    except ValueError:
        log.warning("Skipping unreadable step-history line: %r", line[:200])
        return None


def read_records(path: Path) -> list[dict]:
    """All complete records in *path*, oldest first; each line is parsed once per process."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return []
    ino, offset, records = _tail.get(path, (st.st_ino, 0, []))
    if ino != st.st_ino or st.st_size < offset:  # replaced or truncated: start over
        offset, records = 0, []
    if st.st_size > offset:
        with path.open("rb") as fh:
            fh.seek(offset)
            data = fh.read()
        end = data.rfind(b"\n") + 1  # a line without "\n" is still being written
        records = records + [r for r in map(_parse, data[:end].splitlines()) if r]
        offset += end
    _tail[path] = (st.st_ino, offset, records)
    return records


def append_record(path: Path, record: dict) -> None:
    """Append *record* to *path* as one line in a single ``write()``; group-writable."""
    # ponytail: O_APPEND is atomic across clients on lustre only; NFS loses records
    # (setup --workdir refuses non-lustre). Upgrade path: a file per record.
    data = (json.dumps(record) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o660)
    try:
        os.fchmod(fd, 0o660)  # umask masks the os.open mode
        if os.write(fd, data) != len(data):
            raise OSError(f"short write to {path}")
    finally:
        os.close(fd)


def _grit_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("grit")
    except PackageNotFoundError:
        return "unknown"


def run_id(run_dir: str | Path) -> str:
    """Return the short, stable ID of the run at *run_dir* (first 8 hex of its sha1)."""
    return hashlib.sha1(str(run_dir).encode()).hexdigest()[:8]


def _latest_statuses(records: list[dict], key=str) -> dict[str, str]:
    """Map each record's ``key(run_dir)`` to the status of its most recent record."""
    latest: dict[str, str] = {}
    for r in records:
        if r.get("run_dir"):
            latest[key(r["run_dir"])] = r.get("status", "")
    return latest


def _untracked_dirs(records: list[dict]) -> set[str]:
    """Return the set of run_dirs whose most recent record status is 'untracked'."""
    return {rd for rd, st in _latest_statuses(records).items() if st == "untracked"}


class RunTracker:
    """A workdir's step history (``.grit/runs.jsonl``) and its run dirs."""

    def __init__(
        self,
        workdir: Path,
        *,
        print_only: bool = False,
        registry: "RegistryManager | None" = None,
        hap_prefixes: tuple[str, str] | None = None,
    ) -> None:
        self.workdir = workdir
        self.hap_prefixes = hap_prefixes
        self.grit_dir = workdir / ".grit"
        self.runs_path = self.grit_dir / RUNS_FILE
        self.print_only = print_only
        self._registry_obj = registry

    # ------------------------------------------------------------------
    # Core API
    # ------------------------------------------------------------------

    def start(
        self,
        step: str,
        ticket_id: str,
        tol_id: str,
        *,
        create_dir: bool = True,
        suffix: str = "",
        untracked: bool = False,
    ) -> Path:
        """
        Record step start; create and return the timestamped run_dir.

        Pass ``create_dir=False`` for steps that place output directly in workdir
        and don't need a dedicated run subdirectory.
        Pass ``suffix`` to append a string to the timestamp (e.g. hap prefix) so
        that two steps started within the same second get unique run_dirs.
        Pass ``untracked=True`` to mark the run as non-canonical from the start
        so that ``latest_run_dir`` never returns it.

        The record carries the LSF cluster this host submits to, so a later
        `bjobs` sweep can tell "this cluster has no record of the job" from
        "I asked the wrong cluster".

        In print_only mode: returns a virtual path without touching the filesystem.
        """
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H_%M_%S")
        dir_name = f"{ts}_{suffix}" if suffix else ts
        run_dir = self.workdir / step / dir_name

        if not self.print_only:
            from grit.utils.helpers import lsf_cluster

            if create_dir:
                run_dir.mkdir(parents=True, exist_ok=True)
            status = "untracked" if untracked else "started"
            self._append(
                {
                    "step": step,
                    "timestamp": ts,
                    "status": status,
                    "ticket_id": ticket_id,
                    "tol_id": tol_id,
                    "run_dir": str(run_dir),
                    "job_id": None,
                    "cluster": lsf_cluster(),
                    # lets `_state-update` finish a run on a workdir missing from this
                    # user's registry (`--user`)
                    **dict(zip(("hap1_prefix", "hap2_prefix"), self.hap_prefixes or ())),
                }
            )
            log.debug("Run started: step=%s run_dir=%s untracked=%s", step, run_dir, untracked)

        return run_dir

    def finish(
        self,
        step: str,
        run_dir: Path,
        status: str,
        job_id: str | None = None,
        *,
        outputs: dict[str, str] | None = None,
        untracked: bool = False,
    ) -> None:
        """
        Record step completion (status: 'success' | 'failed').

        Call this after the step's subprocess exits (or after bsub returns a job_id).
        For bsub-submitted jobs, call with status='started' and job_id set; the
        _state-update CLI command will write the final 'success'/'failed' entry
        when the job's -Ep epilogue fires.

        *outputs* maps semantic keys (e.g. 'hap1_fa', 'hap1_pretext') to absolute
        file path strings for the outputs produced by this step.

        Pass ``untracked=True`` when the run this call finishes was started with
        ``start(untracked=True)``, so the recorded status stays 'untracked' instead
        of clobbering it with 'success'/'failed' (which would make the run
        canonical). *outputs* are still recorded, so a later call to
        ``finish(..., "success", outputs=...)`` without ``untracked`` (e.g. via
        `grit retrack`) can promote the run to canonical.
        """
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H_%M_%S")
        record: dict = {
            "step": step,
            "timestamp": ts,
            "status": "untracked" if untracked else status,
            "run_dir": str(run_dir),
        }
        if job_id is not None:
            record["job_id"] = job_id
        if outputs is not None:
            record["outputs"] = outputs
        if not self.print_only:
            self._append(record)
            log.debug("Run finished: step=%s status=%s", step, status)

    def record_job(self, step: str, run_dir: Path, job_id: str) -> None:
        """Append a 'started' record carrying *job_id* for a run that is still 'started'."""
        if self.print_only:
            return
        if _latest_statuses(self.history(step)).get(str(run_dir)) != "started":
            return
        from grit.utils.helpers import lsf_cluster

        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H_%M_%S")
        self._append(
            {
                "step": step,
                "timestamp": ts,
                "status": "started",
                "run_dir": str(run_dir),
                "job_id": job_id,
                "cluster": lsf_cluster(),
            }
        )

    def history(self, step: str | None = None) -> list[dict]:
        """Return all step records, optionally filtered by step name."""
        self._check_migrated()
        records = read_records(self.runs_path)
        if not records and self._ticket:
            records = read_records(self._registry.archive_path(self._ticket["ticket_id"]))
        return [r for r in records if step is None or r.get("step") == step]

    def latest_run_dir(self, step: str, *, include_started: bool = True) -> Path | None:
        """
        Return the run_dir of the last *successful* run for a step, or None.

        If the step only has a 'started' entry (bsub job still running or finished
        but _state-update hasn't fired yet), returns that run_dir as a fallback
        unless ``include_started=False``.
        Run dirs whose most recent record has status 'untracked' are excluded.
        """
        runs = self.history(step)
        untracked_dirs = _untracked_dirs(runs)
        success_runs = [
            r
            for r in runs
            if r.get("status") == "success"
            and r.get("run_dir")
            and r["run_dir"] not in untracked_dirs
        ]
        if success_runs:
            return Path(success_runs[-1]["run_dir"])
        if not include_started:
            return None
        started_runs = [
            r
            for r in runs
            if r.get("status") == "started"
            and r.get("run_dir")
            and r["run_dir"] not in untracked_dirs
        ]
        if started_runs:
            return Path(started_runs[-1]["run_dir"])
        return None

    def run_dir_statuses(self, step: str) -> dict[str, str]:
        """Map each of *step*'s run dir names to the status of its most recent record."""
        return _latest_statuses(self.history(step), key=lambda rd: Path(rd).name)

    def get_output(self, step: str, key: str) -> str | None:
        """
        Return the path string for *key* from the latest successful run of *step*.

        Returns None if no successful run exists or that run recorded no such
        key — an older run never stands in for it. Runs whose most recent record
        has status 'untracked' are excluded.
        """
        run_dir = self.latest_run_dir(step, include_started=False)
        if run_dir is None:
            return None
        for r in reversed(self.history(step)):
            if r.get("status") == "success" and r.get("run_dir") == str(run_dir):
                if r.get("outputs"):
                    return r["outputs"].get(key)
        return None

    def untrack(self, step: str, run_dir: Path | None = None) -> bool:
        """Mark the latest success run of *step* as untracked. Returns True if found."""
        if run_dir is None:
            run_dir = self.latest_run_dir(step)
        if run_dir is None:
            return False
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H_%M_%S")
        self._append(
            {"step": step, "timestamp": ts, "status": "untracked", "run_dir": str(run_dir)}
        )
        return True

    def pending_jobs(self) -> list[dict]:
        """Return records with status='started' that have a job_id (bsub jobs in flight).

        Excludes entries where a later terminal entry (success/failed/untracked) already
        exists for the same (step, run_dir) — prevents re-resolving finished jobs
        on every `grit status` call — and jobs another user submitted: LSF's answer
        about them isn't evidence, and their own epilogue records the outcome.
        """
        me = getpass.getuser()
        all_records = self.history()
        terminal = {"success", "failed", "untracked"}
        latest: dict[tuple, str] = {}
        for r in all_records:
            key = (r.get("step"), r.get("run_dir"))
            latest[key] = r.get("status", "")
        return [
            r
            for r in all_records
            if r.get("status") == "started"
            and r.get("job_id")
            and r.get("user", me) == me
            and latest.get((r.get("step"), r.get("run_dir"))) not in terminal
        ]

    # ------------------------------------------------------------------
    # Output verification
    # ------------------------------------------------------------------

    def verify_outputs(self, step: str, tol_id: str, run_dir: Path | None = None) -> str:
        """
        Check whether a step's expected output files are present.

        Returns one of: 'ok' | 'partial' | 'missing' | 'not_tracked' | 'no_files'
        """
        from grit.core.manifests import STEP_MANIFESTS

        # every hic_remapping_hap{N} shares hic_remapping_hap2's manifest
        manifest = STEP_MANIFESTS.get(re.sub(r"^hic_remapping_hap\d+$", "hic_remapping_hap2", step))
        if manifest is None:
            return "not_tracked"

        patterns = manifest.get("files", [])
        if not patterns:
            return "no_files"  # step verified via exit code only

        check_dir = run_dir if (run_dir and manifest.get("dir") == "run_dir") else self.workdir
        if not check_dir.exists():
            return "missing"

        found = 0
        for pattern in patterns:
            resolved = pattern.replace("{tol_id}", tol_id)
            matches = list(check_dir.glob(resolved))
            if matches:
                found += 1

        if found == len(patterns):
            return "ok"
        elif found > 0:
            return "partial"
        return "missing"

    # ------------------------------------------------------------------
    # Log path helper
    # ------------------------------------------------------------------

    def log_path(self, step: str, run_dir: Path) -> Path:
        """Return path for the per-run log file inside .grit/<step>/<ts>.log."""
        ts = run_dir.name
        step_log_dir = self.grit_dir / step
        step_log_dir.mkdir(parents=True, exist_ok=True)
        return step_log_dir / f"{ts}.log"

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _append(self, record: dict) -> None:
        """Append *record* to this workdir's history, stamped with who ran it and grit's version."""
        self._check_migrated()
        if not self.workdir.is_dir():
            log.warning("No workdir %s; step record not written: %s", self.workdir, record)
            return
        self.grit_dir.mkdir(exist_ok=True)
        append_record(
            self.runs_path, {**record, "user": getpass.getuser(), "grit_version": _grit_version()}
        )

    @cached_property
    def _ticket(self) -> dict | None:
        return self._registry.find_ticket_by_workdir(self.workdir)

    def _check_migrated(self) -> None:
        """Raise if this ticket's history still sits in the registry (pre-0.7.0)."""
        if self._ticket and self._ticket.get("steps"):
            raise click.ClickException("Run `grit init` once to migrate step history to v0.7.0")

    @property
    def _registry(self) -> "RegistryManager":
        if self._registry_obj is None:
            from grit.core.registry import RegistryManager

            self._registry_obj = RegistryManager()
        return self._registry_obj
