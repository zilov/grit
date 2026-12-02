# TODO 67: `grit setup --workdir PATH` — override the ticket's workdir

Status: design, not implemented.

## Problem

Curators who are learning need to set up a real ticket in a workdir of their
choice, away from the derived `…/working/<username>_curation/<tol_id>[.<v>]/`
that the real curation of that ticket uses. The workdir is only where grit
stores outputs and runs its steps; nothing else (draft inputs, curated release
dir, Jira) changes. There is no way to do that today.

A `--workdir` flag on `setup` alone does nothing useful, because the workdir is
not stored state as far as the context is concerned:

- `CurationContext.from_yaml` (`grit/core/context.py`) calls `_derive_workdir()`
  on **every** command, from the draft path + `cfg.username` + `release_version`.
- `RegistryManager.add_ticket()` (`grit/core/registry.py`) stores `workdir` per
  ticket, but `from_ticket`/`from_yaml` never read it back.
- Step history is keyed **by workdir**, not ticket ID: `append_step`,
  `get_steps`, `patch_step_job_id`, `find_ticket_by_workdir` all match
  `Path(t["workdir"]) == workdir`. `RunTracker(ctx.workdir)` writes through them,
  and the bsub epilogue passes `--workdir {ctx.workdir}` to `grit _state-update`.

So the step after `setup --workdir X` would compute the default path, write its
outputs there, and `append_step` would log "no ticket found for workdir" and
drop the record.

## Design

Rule: **a ticket set up with `--workdir` is marked `workdir_override: true` in
its registry entry, and every command then uses the stored `workdir`. A ticket
without the marker derives its workdir exactly as today**, on every command and
on re-running `setup`.

### 1. `from_yaml` takes an explicit workdir

`from_yaml(..., workdir: Path | None = None)`. Non-sandbox branch:
`workdir = workdir or _derive_workdir(...)`. The sandbox (`--dry-run`) branch is
unchanged and ignores the argument — dry-run always lives in
`dry_run_root()/<ticket>`.

New context field `workdir_override: bool = False`, set when the workdir came
from an override (flag or stored), so `run_setup` can write the marker back.

`assembly_curated_dir` is untouched: still derived from the draft path, never
from the workdir.

### 2. `from_ticket` picks the workdir

Today the registry entry is read only for the Jira cache, and not at all under
`refresh_jira` or `--yaml`. Change to read it once, always:

```python
registry = RegistryManager.for_run(dry_run)
entry = registry.find_ticket(ticket_id) or {}
cached = None if (refresh_jira or yaml_override is not None) else entry.get("jira")
...
if workdir_override:                      # setup --workdir
    workdir = workdir_override
elif entry.get("workdir_override"):       # set up with --workdir earlier
    workdir = Path(entry["workdir"])
else:
    workdir = None                        # derive, as today
ctx = cls.from_yaml(..., workdir=workdir)
```

- `workdir_override` is a new `from_ticket` kwarg, passed only by `setup`;
  `build_context(state, *, refresh_jira=False, workdir=None)` forwards it.
- `--yaml` mode now reads the registry too (read-only), so a `--yaml` run of an
  overridden ticket doesn't write to the derived path. Cost: an unreadable
  registry now fails `--yaml` runs with `RegistryError`, as every non-`--yaml`
  command already does.
- `cache_jira` is untouched (writes only the `jira` key, registered tickets only).
- `release_version ≥ 2` only matters for derived workdirs; an override is used
  as given.

### 3. `setup --workdir PATH`

`click.option("--workdir", type=click.Path(path_type=Path))` on `setup_cmd`.
Validation is one function `_check_workdir_override(registry, ticket_id, path)`
in `setup.py`, run before the context is built. It skips the checks when the
normalised path equals the ticket's stored override (re-running setup on the
same path). Otherwise it raises `click.UsageError` on:

1. **Normalise, don't resolve**: `Path(os.path.abspath(path))` — relative paths
   are accepted; symlinks are kept as typed. The stored string is what every
   later command compares against, so `Path ==` in `append_step` /
   `find_ticket_by_workdir` stays exact.
2. **Must be a new folder**: if the path exists (empty or not) — "`--workdir`
   must be a new folder: PATH already exists". This keeps `grit remove`
   (`shutil.rmtree(workdir)`) and `cleanup` safe as they are today, and `setup`
   can never reuse a foreign `original.fa`.
3. **Parent must exist and be writable** (`os.access(parent, W_OK)`). Catches
   typos; `setup` does `mkdir -p` of the leaf + `recurate/`.
4. **Not node-local**: nothing under `/tmp` (jobs on compute nodes would write
   to their own `/tmp`).
5. **Not inside another ticket's workdir** (any registry entry): step records
   would attach to the wrong ticket and `grit remove` of that ticket would
   delete this one. (Equal-to and ancestor-of are already ruled out by 2.)

No location constraint beyond these — no `working/` requirement.

### 4. Re-running `setup` on a registered ticket

| ticket | `--workdir` given | result |
|---|---|---|
| no marker | no | derived as today (unchanged behaviour) |
| marker, stored W | no | keep W |
| marker, stored W | W (same after normalising) | proceed, no checks |
| any, current workdir W | X ≠ W, only `setup_curation` in history | register X with the marker; log that W is left on disk |
| any, current workdir W | X ≠ W, later steps in history | `UsageError`: "has step history under W; `grit remove -t …` and set up again" |

Refuse rather than prompt: step records hold absolute `run_dir`/output paths
under W, while canonical resolution re-globs `ctx.workdir` (`find_latest_dir`,
`_step_output`) — a half-moved ticket resolves canonical files from two trees.
`setup_curation`-only history is allowed because "wrong path right after setup"
is the one realistic correction.

There is no way to drop the marker short of `grit remove` + `setup` — not
needed for training tickets.

`run_setup` passes `workdir_override=ctx.workdir_override` to `add_ticket`,
which stores the key (`True` only; absent otherwise, so existing entries are
unchanged).

### 5. Modes

- **`--print-only`**: validation runs (read-only); printed commands show the
  override path; `run_setup` already skips `add_ticket` and the tracker, so
  nothing is registered. `cache_jira` still writes, as documented.
- **`--dry-run --workdir PATH`**: allowed. Runs the same validation (filesystem
  checks against the real path; the "inside another ticket" check against the
  sandbox registry), then prints `[dry-run] would create workdir → PATH` without
  creating it. Everything else goes to the sandbox as usual —
  `ctx.workdir = dry_run_root()/<ticket>`, no marker stored in the sandbox
  registry.
- **`--yaml`**: see §2 — an overridden ticket's stored workdir is honoured.

### 6. Touch points (complete list from grep)

Change:
- `grit/core/context.py` — `from_yaml(workdir=)`, `workdir_override` field,
  `from_ticket(workdir_override=)` + always reading the entry; `workdir` field
  comment.
- `grit/core/registry.py` — `add_ticket(..., workdir_override=False)` stores the
  marker.
- `grit/core/click_cli.py` — `build_context(..., workdir=None)`.
- `grit/steps/pre_curation/setup.py` — `--workdir` option,
  `_check_workdir_override`, the §4 table, dry-run "would create" line,
  `add_ticket(..., workdir_override=ctx.workdir_override)`.
- `grit/core/status.py:687-695` — the curated-dir fallback walks
  `workdir.parent.parent.parent / "assembly" / "curated"`, which is wrong for an
  overridden workdir; use `ctx.assembly_curated_dir` (derived from the draft
  path) when `ctx` was built, keep the walk only when it wasn't.

Already correct, no change (they read `entry["workdir"]` or `ctx.workdir`):
- `_state-update` / `_state_update_epilogue` (gets `ctx.workdir`), `RunTracker`,
  `append_step`/`get_steps`/`patch_step_job_id`/`find_ticket_by_workdir`.
- `status` (global + `-t`), `_resolve_tracker` (`untrack`/`retrack`),
  `refresh_statuses`, `_refresh_pending_jobs`, `cleanup` (`grit/core/cleanup.py`),
  `remove` (unchanged; its home/`/`/`len(parts) < 4` guard stays), `done`/`reopen`.
- `require_workdir` (checks `ctx.workdir`).
- `resolve_ticket` / `complete_ticket` — key on ticket and ToL ID, not path.
  `resolve_ticket`'s ambiguity listing prints `Path(workdir).name`, which for an
  override may not be the ToL ID; cosmetic.
- Tutorial: `_value_opts()` picks up the new option automatically; no lesson
  uses it, so `tests/test_tutorial.py` needs nothing.
- No script under `grit/scripts/` builds a `working/` path.

### 7. Out of scope

- The curated release dir is untouched by this task (derived from the draft
  path; `finalize-qc --curated-dir` already exists).
- **Silent workdir move for non-overridden tickets**: if the derived path changes
  after setup (Jira `release_version` edited, `username` changed, YAML pointed at
  a new draft), later commands move to the new path and `append_step` drops their
  records. Pre-existing; this task leaves derived tickets exactly as they are.
- **TODO 65 (cross-user)**: Phase 1 finds a colleague's workdir by deriving it
  from her username, so an overridden ticket is invisible to `-u`. Note in 65's
  open questions.
- **TODO 63 (registry lock)**: the §3.5 check is a read followed by
  `add_ticket`'s write — the usual race, no worse than today.

### 8. Tests

`tests/test_context.py`:
- `from_yaml(workdir=X)` uses X and does not call `_derive_workdir`.
- `from_ticket`: entry with marker → stored workdir, even when the derived path
  differs (yaml_override, cached-Jira and `refresh_jira=True` paths); entry
  without marker → derived even when the stored path differs (today's
  behaviour); `workdir_override` kwarg beats both; dry-run → sandbox path.

Setup tests:
- relative path stored absolute; existing path (empty and non-empty) →
  `UsageError` "must be a new folder"; parent missing → `UsageError`; `/tmp/...`
  → `UsageError`; inside another ticket's workdir → `UsageError`.
- `add_ticket` stores `workdir_override: true` only for an override.
- re-run: overridden ticket without `--workdir` keeps the stored path; same
  `--workdir` → proceeds; different `--workdir` with only `setup_curation` →
  moved; with a later step → `UsageError`; non-overridden ticket re-run → derived.
- `--print-only --workdir X` writes no registry entry and creates nothing;
  `--dry-run --workdir X` validates, prints the would-create line, does not
  create X, and uses the sandbox workdir.

`tests/test_status.py`: curated-dir fallback uses `ctx.assembly_curated_dir`.

End to end: a step after `setup --workdir X` records into the ticket
(`get_steps(X)` non-empty) — the bug this design exists for.

### 9. Docs

- `CHANGELOG.md` `[Unreleased]`, *Added*: `grit setup --workdir PATH` sets up a
  ticket in a new directory of your choice (e.g. for training) instead of
  `working/<user>_curation/<tol_id>`; every later command uses it.
- `CLAUDE.md` "Workdir derivation" paragraph: replace its first sentence with

  > **Workdir derivation:** computed from the draft assembly path by replacing
  > `assembly/draft` → `working`, appending `/<username>_curation/<tol_id>/` —
  > or `<tol_id>.<v>` for release version v ≥ 2 — on every command, unless the
  > ticket was set up with `setup --workdir PATH` (a new folder; for training).
  > That marks the registry entry `workdir_override: true`, and `from_ticket`
  > (`--yaml` included) then uses the stored `workdir`, since step history is
  > keyed by workdir. `setup` refuses to change a ticket's workdir once steps
  > other than `setup_curation` have run. `--dry-run` always uses
  > `dry_run_root()/<ticket>`. The curated dir never depends on the workdir.

  (the `from_ticket` release-version sentence stays.)

## Decisions

- **Use case**: training — learners set up a ticket in a workdir of their
  choice. The workdir only holds grit's outputs and runs.
- **Curated dir**: not part of this task; stays derived from the draft path
  (`finalize-qc --curated-dir` exists for elsewhere).
- **Existing path**: `--workdir` must be a new folder; an existing path, empty
  or not, is an error. `grit remove` unchanged.
- **Location**: no constraint beyond the basic checks in §3.
- **Changing the workdir after later steps**: refused.
- **Re-running setup**: a ticket set up with `--workdir` keeps its stored path
  (registry marker `workdir_override: true`); a ticket without it is derived
  exactly as today.
- **`--dry-run --workdir`**: allowed; validates and prints the path it would
  create, creates nothing, everything else in the sandbox.
