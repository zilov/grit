# TODO 63: Lock directory around registry read-modify-write (CORR-02)

## Problem

Every registry mutation in `grit/core/registry.py` is an unserialised
read-modify-write of the whole `grit_registry.json`: `_load()` → change in
memory → `_save()`. `_atomic_write()` stops a concurrent writer from corrupting
the file, but not from losing a record:

1. epilogue A loads v1, epilogue B loads v1;
2. A saves v1+A;
3. B saves v1+B — A's `success` record is gone.

The file stays valid, nothing errors, and A's record survives only in `.bak`
until the next write replaces it. A lost `finish` leaves the run `started`
until the bjobs sweep resolves it; a lost `start` is never recovered.

Realistic triggers: two bsub epilogues (`grit _state-update`) finishing at the
same moment on different compute nodes, or an epilogue racing a curator's
`grit status` / step on the login node. The registry is per user
(`~/.grit/`), so the race is between one curator's own processes — a shared
`grit` module does not widen it.

Not chosen:

- **`flock`/`fcntl`** — depends on NFS `lockd`, unreliable across hosts
  (`TODO/51_open_core_extraction.md`).
- **Append-only journal** (one file per event, replayed over the JSON) — fixes
  it without a lock, but brings back a second store plus replay/compaction
  logic, i.e. partly undoes TODO 34. Revisit only if moving off JSON entirely.

## Design

A lock **directory** next to the registry: `mkdir` is atomic on NFS (exactly
one client gets success, the rest `EEXIST`), unlike `flock`. No format change,
no migration, `.bak`/snapshots unchanged.

```python
_LOCK_STALE_SECONDS = 60


@contextmanager
def _locked(self):
    """Hold the registry lock directory for one read-modify-write."""
    self.dir.mkdir(exist_ok=True)
    lock = self.dir / f"{self.registry_path.name}.lock"
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > _LOCK_STALE_SECONDS:
                    log.warning("Registry: removing stale lock %s", lock)
                    lock.rmdir()
            except FileNotFoundError:
                pass  # released between mkdir and stat
            time.sleep(0.1)
    try:
        yield
    finally:
        lock.rmdir()
```

Wrap the `_load() … _save()` span of every mutator in `with self._locked():`

| method | line (now) |
|---|---|
| `add_ticket` | `registry.py:119-145` |
| `update_status` | `registry.py:149-153` |
| `mark_cleaned_up` | `registry.py:165-169` |
| `delete_ticket` | `registry.py:176-183` |
| `append_step` | `registry.py:229-233` |
| `patch_step_job_id` | `registry.py:248-259` |
| `refresh_statuses` (the load…save after `_refresh_pending_jobs()`) | `registry.py:273-302` |

Rules:

- **The lock is not re-entrant.** Never hold it across a call that writes
  through another mutator. `refresh_statuses` must call
  `_refresh_pending_jobs()` *before* taking the lock — that path runs `bjobs`
  (slow, possibly hanging) and writes via `tracker.finish()` → `append_step`,
  which takes the lock itself.
- **Reads stay unlocked.** `get_steps`, `find_ticket`, `complete_ticket`, etc.
  read a file that `os.replace` always swaps whole, so they never see a partial
  write. `complete_ticket` must stay lock-free anyway (Tab completion never
  blocks).
- **No timeout error.** A waiter blocks at most ~`_LOCK_STALE_SECONDS` before
  breaking a stale lock; a real write holds it for milliseconds. Epilogues can
  afford the wait; raising instead would drop the very record we are protecting.
- `--dry-run` gets its own lock for free: `self.dir` is the sandbox dir.

Known ceilings (mark with `ponytail:` comments in the code):

- Stale detection compares local `time.time()` with the NFS server's mtime;
  60s covers normal clock skew between farm nodes.
- Two waiters that both judge the same lock stale can race: the second `rmdir`
  may remove the lock the first just took. Needs a dead process holding the
  lock *and* two concurrent waiters; upgrade path is an owner token
  (`host.pid` file inside the dir) checked before `rmdir`.
- grit versions without this change ignore the lock. Epilogues of jobs
  submitted before the upgrade call the old binary (absolute `argv[0]`), so the
  race remains until those jobs drain.

## Tests

`tests/test_registry.py`:

- N (e.g. 8) `multiprocessing` workers each `append_step` 20 records to the
  same ticket in a `tmp_path` registry → all 160 records present. Fails on
  `main` today.
- A pre-created lock dir with mtime set > 60s in the past (`os.utime`) does not
  block `append_step`; a fresh one does (worker still blocked after a short
  join timeout, finishes once the dir is removed).
- After a mutator raises mid-write, the lock dir is gone.

## Docs

- `registry.py` module docstring: replace "Writes are still not serialised
  across hosts…" with the lock rule.
- `CLAUDE.md` → *Registry durability*: replace the last paragraph (CORR-02)
  with "mutators take `_locked()`; not re-entrant; never hold it across `bjobs`
  or another mutator".
- `TODO/49_architecture_assessment.md`: mark CORR-02 done.

## Status

Superseded by TODO 68 (step history in an append-only `<workdir>/.grit/runs.jsonl`): the racing writes left the registry, so no lock is needed. Not implemented.
