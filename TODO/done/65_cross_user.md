# TODO 65: Work on a colleague's ticket (`--user/-U <username>`, `grit fork`)

Status: done (branch `feat/cross-user`).
The flag is `--user/-U`: `-u` was already `--untracked`.

## Problem

A colleague asks "can you look at RC-1234?", sends a bug from their ticket, or
is a new curator whose ticket needs fixing before they run `pp`. Today the only
way is to ask them to paste their `grit status`, or to take the ticket over.

Their registry is out of reach, and that is a permissions fact, not a code gap:
`~/.grit/grit_registry.json` is `0600` and home dirs are `drwxr-x---` with group
`nogroup`. Their workdir is shared: `working/<username>_curation/<tol_id>/` on
lustre is group-writable and setgid (`tolengine`), derived from the username
alone (`_derive_workdir`, `grit/core/context.py`). After 68 the step history
lives there too, in a group-writable append-only `runs.jsonl`.

The registry is never needed: tol_id, prefixes and release version come from
Jira/YAML, the workdir from the username, the ticket status is re-derived from
history by the owner's next `refresh_statuses`. Exception, accepted: a ticket
set up with `setup --workdir PATH` (training) has an underivable workdir.

## Design

Three intents, three commands — no mode inferred from who owns what:

| intent | command | writes to her ticket |
|---|---|---|
| look | `grit status -t X -U alice` | nothing |
| fix it for her | `grit <step> -t X -U alice` | yes, tracked |
| debug on her data | `grit fork -t X -U alice --workdir PATH`, then `grit <step> -t X` | nothing |

### `-U alice` — shared

- Global option on `GlobalState`; `build_context` passes `username=alice`, so
  the workdir is hers. `ctx.username` stays "the ticket owner" (Jira Curator in
  64 is hers automatically); the actor is the OS user, which 68 records as
  `user`.
- Never touches any registry: neither hers (unreadable) nor mine.
  `done`/`reopen`/`remove`/`cleanup` with `-U` → `UsageError`.
- `--dry-run` and `-U` together → `UsageError`; the sandbox has no colleagues.

### Phase 1 — look: `grit status -t X -U alice`

Reads `<her workdir>/.grit/runs.jsonl`, shows the usual tables. Read-only:
skips the bjobs sweep entirely (it may write). No history yet (ticket last run
before 68): canonical-files table from the filesystem resolvers, and say so.
Global `status -U alice` (no `-t`) has no ticket list to read — left out.

### Phase 2 — fix it for her: `grit <step> -t X -U alice`

Tracked by default: the point is that she can then run `pp` with the right
canonicals. `--untracked` (already injected by `GritCommand`) for a one-off
look at a single step; it can't serve a chain — an untracked run is never
canonical, so the next step would silently read her old output.

- One warning line before anything runs: `writing to alice's RC-1234 history`.
- Runs, epilogue included, are mine (my quota, audit trail, `user` = me); the
  epilogue appends `success`/`failed` to her `runs.jsonl` as it does to mine.
- **umask 002** for every command and job on a foreign workdir (`_submit_bsub`
  prefixes `umask 002 &&`; local steps set `os.umask`). setgid gives my files
  her group but not `g+w`, and her `grit cleanup` truncates/gzips in place.
- **bjobs sweep skips records whose `user` isn't me** (`_refresh_pending_jobs`,
  `status`'s fallback). Whether LSF answers `bjobs <id>` for another user's job
  is unchecked; if it says `not found`, `_resolve_gone_job` would mark my
  in-flight run `failed` (terminal). Same rule as `cluster`: an answer from
  someone who couldn't know is not evidence. My epilogue records the outcome.
- `status -t` gets a **By** column, shown only when some record's `user`
  differs from the owner, so she can see who moved a canonical.
- `untrack`/`retrack` work on any record, hers or mine; append-only keeps who
  did what.
- `finalize-qc`/`pp` allowed (that is what fixing a ticket ends in), behind the
  same warning.

### Phase 3 — debug on her data: `grit fork -t X -U alice --workdir PATH`

A frozen copy of her state at the moment of the bug, so her ticket can move on
while I iterate, and nothing I run can reach her canonicals.

- Copies the complete lines of her `runs.jsonl` into `PATH/.grit/runs.jsonl`
  and adds X to **my** registry with `workdir_override: true` (the `setup
  --workdir` mechanism) and `forked_from: alice`. From then on every command is
  a plain `grit <step> -t X`.
- Her recorded `run_dir`/`outputs` are absolute, so `find_canonical_*` resolve
  to her files until one of my runs (newer timestamp) takes over — in my copy
  only. Her dirs are only ever read.
- **Publishing is redirected**, the real danger: `assembly_curated_dir` does
  not depend on the workdir, so a forked `finalize-qc` would overwrite her
  curated release. `forked_from` → curated dir is `PATH/curated/` (as
  `--dry-run` does with the sandbox), `pp` and Jira writes (64) refused.
- Her `started` records are skipped by my bjobs sweep (`user` ≠ me).
- `done`/`remove` on a fork touch only `PATH` and my registry entry; a ticket
  I already own can't be forked over (`UsageError`).

### As built (phases 1-2)

- `--user/-U` is injected by `GritCommand` and added to `status`/`untrack`/
  `retrack`; `done`/`reopen`/`remove`/`cleanup` simply don't have it.
  `from_ticket(owner=...)` swaps the config username and skips the registry;
  `ctx.foreign` marks the context (pp then skips `mark_done`).
- umask: `GritCommand` sets `os.umask(0o002)`; `_submit_bsub` prefixes
  `umask 002 &&` whenever the process umask is 002 (also for a curator whose
  own umask is 002 — harmless). Whether LSF propagates umask on farm22 was
  tested and came out inconclusive, so the prefix doesn't rely on it.
- My epilogue finishing a run on her workdir: `_state-update` looks the
  workdir up in *my* registry, which doesn't know it, so start records now
  carry `hap1_prefix`/`hap2_prefix` and `_state-update` falls back to the
  run's start record for tol_id and prefixes.
- The sweep skip lives in `RunTracker.pending_jobs()`, so both
  `_refresh_pending_jobs` and `status`'s fallback get it.

### As built (phase 3)

- `grit fork` is a plain command (`-t`, `-U` required, `--workdir`
  required), reusing `setup`'s `_check_workdir_override` (new folder, lustre).
- finalize-qc's NFS map copy (`curated_pretext_maps_nfs`, a shared dir) is
  redirected too, to `PATH/curated/pretext_maps/`; `fork` pre-creates the
  two-level `<c>_fork/<c>_fork/` dir `_resolve_nfs_dest` globs for.
- No Jira writes exist yet (TODO 64); when they land they must check
  `ctx.forked_from` too.

### Open questions

- Opt-in: should a curator be able to forbid `-U` writes to their workdir (a
  marker file in it)? Group permissions allow it either way. Skipped for now;
  add when someone asks.
- Does `bjobs <id>` show another user's job on farm22/tol22? Decides whether
  the sweep could ever judge foreign records instead of skipping them.

## Tests

- `-U alice`: workdir derived from alice; record `user` is the OS user;
  `done`/`remove`/`cleanup`/`--dry-run` refused; no registry written.
- `status -U` writes nothing (registry and `runs.jsonl` unchanged, no bjobs).
- Sweep ignores a `started` record with a job_id and a foreign `user`.
- Submitted command starts with `umask 002` on a foreign workdir, not on own.
- By column appears only with a foreign record.
- Fork: copied history resolves canonicals to the source paths; a forked run
  becomes canonical in the fork only; source `runs.jsonl` unchanged; forked
  `finalize-qc` copies into `PATH/curated/`; `pp` refused; forking an own
  ticket refused.
