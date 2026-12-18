# TODO 68: Step history in the workdir, one append-only JSONL (supersedes TODO 63)

## Problem

CORR-02 (`TODO/63_registry_lock.md`): every registry mutation is an
unserialised read-modify-write of the whole `~/.grit/grit_registry.json`, so two
concurrent writers can silently lose a record (a lost `finish` strands a run as
`started` until the bjobs sweep; a lost `start` is never recovered).

The only writers that race are the **step-history** writes, `append_step` and
`patch_step_job_id`: bsub epilogues (`grit _state-update`) on compute nodes
against each other and against the curator on the login node. Every other
mutator (`add_ticket`, `update_status`, `cache_jira`, `refresh_statuses`,
`mark_cleaned_up`, `delete_ticket`) runs only from the curator's interactive
commands; the epilogue reads the registry (`find_ticket_by_workdir`) and
writes only through `tracker.finish()`.

The history also makes the file big and ever-growing: on 2026-12-02 the
registry held 110 tickets (10 active), 3083 step records, **1.35 MB**, and
every epilogue rewrites all of it plus `.bak`.

TODO 63's lock directory fixes the race but adds a non-re-entrant lock, a
stale-lock heuristic, a rule against holding it across `bjobs`, and two known
races of its own. It is not needed if the racing writes leave the registry.

## Design

### Store

One append-only file per workdir, one JSON record per line:

```
{workdir}/.grit/runs.jsonl
```

- Write = `os.open(O_WRONLY | O_APPEND | O_CREAT)` + **one** `os.write` of the
  whole line (`json.dumps(record) + "\n"`) + close. No lock, no
  read-modify-write: Lustre serialises `O_APPEND` writes across clients
  (verified on farm22, below). A short write raises.
- Named `runs.jsonl`, not `runs-<ticket>.jsonl`: a workdir holds exactly one
  ticket (re-releases get `<tol_id>.<v>`), `RunTracker` is built from a workdir
  at 7 call sites and knows no ticket, and every record already carries
  `ticket_id`.
- Permissions: create with `0660` and `fchmod` (umask masks the `os.open`
  mode) — not `_atomic_write`'s `0600`, so a colleague's epilogue can append
  (65). `.grit/` is already `2775` with the workdir's setgid group.
- `.grit/` already exists in every workdir (per-run logs, `RunTracker.log_path`).

### `RunTracker` owns the store

All history access already goes through three registry calls in
`grit/core/run_tracker.py` (`append_step`, `patch_step_job_id`, `get_steps`),
so the change is confined to `RunTracker` + `registry.py`:

- `start()` / `finish()` / `untrack()` append a line.
- Two new fields on every record, impossible to backfill later:
  - `user` — `getpass.getuser()`, who ran it. Not `ctx.username`: under
    `-u alice` (65) that is the ticket owner, used to derive her workdir.
    The v0.7.0 migration stamps old records with the user running it (the
    registry's owner).
  - `grit_version` — `importlib.metadata.version("grit")`, for telling which
    version produced a run when a bug comes in.
- `record_job()` appends one more `started` record carrying `job_id` instead of
  patching the existing one. Already handled downstream: `status.py`'s table
  collapses all records of a run_dir into one row and takes `job_id` from any
  of them; `pending_jobs()` finds the record with `job_id` and checks the run's
  latest status.
- `history()` reads `runs.jsonl` only, or the archive once it is gone.
- Remove `append_step`, `get_steps`, `patch_step_job_id` from `RegistryManager`.
- The two direct readers of `ticket["steps"]` go through `history()` too:
  `refresh_statuses` (`registry.py:294`) and `_last_ticket_timestamp`
  (`status.py:48`, below).

### Reads: incremental per-process cache

A single `grit status -t` calls `history()` 62–71 times. Lines are only ever
appended, so each call reads just the bytes past the last offset:

```python
# ponytail: module-level cache, safe only because the file is append-only
_tail: dict[Path, tuple[int, list[dict]]] = {}  # runs.jsonl -> (offset, records)


def _records(path: Path) -> list[dict]:
    """All complete records in *path*, oldest first; each line is parsed once per process."""
    offset, records = _tail.get(path, (0, []))
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return []
    if size > offset:
        with path.open("rb") as fh:
            fh.seek(offset)
            data = fh.read()
        end = data.rfind(b"\n") + 1  # a line without "\n" is still being written
        records = records + [r for r in map(_parse, data[:end].splitlines()) if r]
        _tail[path] = (offset + end, records)
    return records
```

`_parse` returns None and logs a warning for a line that isn't JSON (see
ceilings). One `stat` per call, so a record an epilogue appends while a long
command runs (`finalize-qc` blocking on QV's `bsub -K`) is seen immediately.

### Migration: one release only (v0.7.0)

This ships as v0.7.0. Curators run `grit init` once after upgrading (release
note). The migration lives in its own module, `grit/core/migrate_v070.py`,
called from `init_cmd` with one line, and is deleted with its test and the guard
below in the next minor release — nothing about the old format stays in the
code.

`grit init`, besides config + completion as today, moves every ticket's
registry `steps` out of the registry:

1. Workdir exists → append the records to `<workdir>/.grit/runs.jsonl`
   (creating `.grit/` if needed), each stamped `user` = `getpass.getuser()`
   (no `grit_version`: unknown). Records already in the file are skipped
   (key: `step`, `run_dir`, `status`, `timestamp`, `job_id`), so a re-run or a
   crash between this step and 4 never duplicates.
2. Ticket is `done` → also write the archive (below) from the resulting
   `runs.jsonl`; workdir gone → archive only, from the `steps`.
3. Ticket is `done` and has no `done_at` → set it from the last step's
   `timestamp`, before the steps that held it disappear.
4. Drop `steps` from the entry; one registry save at the end (`.bak` +
   snapshot keep the pre-migration version). A `.grit/` that can't be written
   (permissions, lustre down) leaves that ticket's `steps` in place and is
   listed in the summary.

Prints `N tickets migrated (W to workdir, A archive only), K left in registry`
and the registry size before → after. Idempotent, so the release note can say
"run `grit init`" to everyone, new or not. No effect on the dry-run sandbox
(`rm -rf ~/.grit/dry_run`).

**Guard (v0.7.0 only):** `history()` raises
`ClickException("Run `grit init` once to migrate step history to v0.7.0")` when
the ticket's registry entry still has a non-empty `steps`. Forgetting `init`
gives a clear error instead of an empty history.

**No legacy read.** `history()` never reads registry `steps`. The case that
seemed to need it — an epilogue of a job submitted before the upgrade, whose
old binary (absolute `argv[0]`) appends `success` to the registry after the
migration — is already covered: the run was migrated as `started` with its
`job_id` (patched in at submission), and a `started` run with a `job_id` and no
finish is exactly what the bjobs sweep resolves (`_resolve_gone_job`: outputs
on disk → `success` from any host, none on the same cluster → `failed`). The
late write only re-adds a `steps` key, which the guard then reports and another
`grit init` clears.

After the next minor release the guard is gone too: a registry nobody migrated
keeps `steps` that are silently ignored, and canonical resolution falls back to
the filesystem. Migrating then means running `grit init` from v0.7.0.

### Registry becomes a ticket list

Left in `grit_registry.json`: `ticket_id`, `tol_id`, `species`, `workdir`,
`added_at`, `status`, prefixes, `workdir_override`, `cleaned_up`, the `jira`
cache, and one new field:

- `done_at` — set by `update_status(..., "done")`. `_last_ticket_timestamp`
  (`grit/core/status.py:46`) reads it first, then `added_at` (the migration
  sets it for done tickets). Needed because done-ticket stats ("this week/month/quarter",
  "Last 3 months") used the last step's timestamp.

The `jira` cache cannot move to the workdir: the workdir is derived from the
ticket YAML, which the cache locates (TODO 64 doesn't change that).

Remaining race, accepted: two *interactive* commands at once (two `setup`s, or
`status` racing a step in another terminal) can still lose a registry write.
A lost `status` is re-derived by the next `refresh_statuses`, a lost
`cache_jira` re-fetched; only a lost `add_ticket` is visible. Revisit (TODO 63's
lock) only if something starts writing the registry from compute nodes again.

### Archive on `done`

History in the workdir dies with it (lustre purge, a colleague's cleanup); in
the registry it survived. So `grit done` also copies `runs.jsonl` to
`~/.grit/history/<ticket_id>.jsonl` via `_atomic_write` (0600, the curator's own
copy). `history()` = the workdir file, or the archive when the workdir file is
gone. While the workdir exists it stays the source, so `reopen` + new
runs + `done` just overwrite the archive. `--dry-run` archives under the
sandbox dir (`self.dir`). ~1.3 MB in total today, written once per ticket.

### Modes

- `--dry-run`: the sandbox workdir gets its own `.grit/runs.jsonl`; nothing else.
- `--print-only`: writes nothing, as today.
- `setup --workdir PATH`: history follows the workdir, as step history is
  already keyed by it.
- `grit remove`: `rmtree(workdir)` takes the history with it, and
  `delete_ticket` removes the archive.

### Ceilings (mark with `ponytail:` comments)

- **NFS.** `O_APPEND` from several NFS clients is not atomic (the client
  appends at the size it last saw). Measured with the lustre test below on NFS
  home: **8000 of 18000 lines survived**, two of five hosts lost entirely, no
  torn lines — records silently overwritten. Real workdirs are on lustre. The
  `--dry-run` sandbox is on NFS home but writes from one process, no epilogues,
  so it is safe. `setup --workdir` on NFS would take concurrent epilogues, so
  it refuses a path not on lustre (filesystem type from `/proc/mounts`).
  Upgrade path if NFS workdirs are ever needed: a file per record.
- **Torn line.** A write cut mid-line (quota, ENOSPC) leaves a fragment the
  next append glues onto; the reader skips that line with a warning and loses
  that record. Needs a failing single small `write()`. Killing the writer does
  not do it (lustre, 2026-12-02): 4 writers of 4 MB lines `bkill`ed mid-run
  next to 4 small writers on 4 hosts → 0 bad lines, every writer's lines
  contiguous, small writers unaffected — a kill lands between `write()`s, not
  inside one. Left untested: quota/ENOSPC and a node crash.
- A job killed by `bkill` or `TERM_MEMLIMIT` still runs its `-Ep` epilogue,
  with `LSB_JOBEXIT_STAT=33280` (non-zero → `failed`), verified the same day;
  only a node crash skips it, which the bjobs sweep covers.
- Record order across hosts follows their clocks. `start` (login node) and
  `finish` (compute node) are minutes–hours apart, farm clock skew is seconds.
- A run finished in the workdir after `done` without `reopen` (a late
  epilogue) is missing from the archive until the next `done`.

## Benchmark (2026-12-02, farm22, real registry)

Script outside the repo: all 3083 records written into each ticket's real
lustre workdir (as a JSONL and, for comparison, a file per record), registry
copies on NFS home, `bjobs` stubbed; `status` command time only, 4 runs, fresh
process each. `-t` output identical across all three.

| | registry (now) | file per record + cache | `runs.jsonl` + offset cache |
|---|---|---|---|
| `grit status` (10 active) | 0.24–0.26 s | 0.17–0.25 s | 0.06–0.07 s |
| `status -t RC-3290` (47 records) | 0.58–0.71 s | 0.27 s | 0.14–0.15 s |
| `status -t RC-4833` (83 records) | 0.68–0.70 s | 0.36–0.48 s | 0.17–0.19 s |

Registry shrinks 1.35 MB → 38 KB.

Concurrent append on lustre: 9 writers on 5 clients (4 `oversubscribed`
compute nodes + farm22-agentic1), started together by a barrier, 2000 lines of
~700 B each into one file: 18000/18000 lines parse, every writer's lines
complete and in order, 17081 host switches in the file (genuinely
interleaved). Under that contention one append costs ~1 ms; grit writes a few
per step.

## Tests

- 8 `multiprocessing` workers × 20 `finish()` records on one workdir → all 160
  present, in per-worker order (TODO 63's test; fails on `main` today).
- A trailing line without `"\n"` is not returned, and is once completed; a
  garbage line between two records is skipped with a warning, both records
  returned.
- A record appended by another process after the first `history()` call is
  returned by the second.
- `grit init` migration on a `tmp_path` registry with three tickets (active
  with workdir, done with workdir, done without): records land in
  `runs.jsonl` / archive with `user` set, `steps` gone, `done_at` set from the
  last step; `history()` after equals the registry `steps` before; a second
  `init` changes nothing; a pre-existing record in `runs.jsonl` is not
  duplicated; an unwritable workdir keeps its `steps`. Deleted with the module.
- Guard: an entry with `steps` → `history()` raises; without → doesn't.
- A migrated `started` record with a `job_id` whose outputs exist is resolved
  to `success` by the bjobs sweep (the late old-binary epilogue case).
- `record_job()` → `pending_jobs()` returns the run with its `job_id`; the
  status table shows one row.
- `_last_ticket_timestamp` prefers `done_at`.
- `done` writes the archive; with `runs.jsonl` removed, `history()` returns
  the same records; `delete_ticket` removes the archive.
- `runs.jsonl` is created `0660` under umask 022.
- `setup --workdir` refuses a path whose `/proc/mounts` type isn't `lustre`
  (mounts table mocked).
- Every new record carries `user` (the OS user, also when `ctx.username`
  differs) and `grit_version`.

## Docs

- `registry.py` and `run_tracker.py` module docstrings: where history lives.
- `CLAUDE.md` → *Registry durability*: history is `<workdir>/.grit/runs.jsonl`,
  append-only, one `write()` per line, group-writable; the registry is written
  only by interactive commands; `done` archives to `~/.grit/history/`. Drop the
  CORR-02 paragraph. Don't document the migration there (it is temporary).
- `CHANGELOG.md` under v0.7.0: the change with a link to this TODO, plus
  "after upgrading, run `grit init` once". TODO references stay out of the
  code, the error message and the release note to curators.
- `TODO/49_architecture_assessment.md`: CORR-02 done.
- Move `TODO/63_registry_lock.md` to `TODO/done/` noting it was superseded.
- `TODO/65_cross_user.md` already assumes this store (Phase 1 reads
  `runs.jsonl`, Phase 2 appends to it, both rely on `user`).
