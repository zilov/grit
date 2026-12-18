# TODO 70: grit cleanup misses ~200 GB on done tickets

## Problem

Audit of the 108 done tickets in dz11's registry (2026-12-18): all are
`cleaned_up=True`, yet their workdirs still hold 330 GB. What `grit cleanup`
(`grit/core/cleanup.py`) leaves behind:

| GB | What | Why cleanup misses it |
|---|---|---|
| ~65 | FastK `.ktab.N`/`.post.N` at `rename_and_orient/` root (legacy layout, lpTriDicc2) | 1b only looks inside kept run dirs |
| 49 | raw fastga `*_FastGA*.paf`, `.1aln`, `*_add_NM.delta`/`.coords(.idx)`, `tmp`, `tmp2` in the kept fastga run dir | nothing prunes inside a kept fastga dir |
| 20 | `*.renamed.fa` at `rename_and_orient/` root (legacy) | only subdirs are considered |
| 15 | FastGA db `.X.bps` / `X.gix` / `X.1gdb` (fastga writes them next to its input FASTA, e.g. in the pretext_to_asm run dir) | `_is_fastk_index_file` matches only `.ktab.`/`.post.` |
| ~36 | `microchromosome_second_shot`, `microchromosome_combine`, `pretext_to_asm_recurate[_hap2]`, `blast_contaminants`, `rename_and_orient_hap2` with several run dirs each | not in `_STEPS_KEEP_LATEST` |
| 3 | BUSCO scratch under `busco_out/run_*/…` | `_BUSCO_SCRATCH_GLOBS` assume `run_*` directly in the run dir |

Not in scope: `*_hr.pretext` (35 GB, curation input map) — deleting it is a
team decision; legacy one-offs (`busco5/`, `pretext_to_asm_micro/`,
`racetest_*`) — delete by hand.

Also two correctness issues:

1. **`reopen` never resets `cleaned_up`.** aRanArv1 (RC-4371) was cleaned on
   Aug 4, reopened, re-run on Aug 12 and marked done again — cleanup skips it
   forever, so it has 2 run dirs in pretext_to_asm, fastga and hic_remapping*.
2. **`_latest_run_dir` may keep a non-canonical dir.** It calls
   `latest_run_dir(step)` with the default `include_started=True` (keeps the
   dir of a run that later failed when there is no success), and its
   alphabetical fallback does not skip `untracked`/`started` dirs. Canonical
   resolution uses `include_started=False` and `find_latest_dir(...,
   settled_only=True)`.

## Design

All in `grit/core/cleanup.py` plus one line in `registry.py`.

1. `RegistryManager.update_status`: when status leaves `done`, pop
   `cleaned_up`.
2. `_latest_run_dir`: `tracker.latest_run_dir(step, include_started=False)`;
   in the alphabetical fallback skip dirs whose
   `tracker.run_dir_statuses(step)` is `untracked`/`started`. (Not
   `find_latest_dir` — it needs a `CurationContext`.) With this, the kept dir
   of a step is the one canonical resolution reads (`_step_output` uses the
   same call), so no separate canonical check is needed.
3. `_is_fastk_index_file` → also match FastGA db files (`.bps`, `.gix`,
   `.1gdb`). Still applied to kept dirs only: fastga writes them next to its
   input FASTA, which is inside a kept run dir (pretext_to_asm,
   rename_and_orient); older dirs go whole.
4. Add to `_STEPS_KEEP_LATEST`: `microchromosome_second_shot`,
   `microchromosome_combine`, `pretext_to_asm_recurate`,
   `pretext_to_asm_recurate_hap2`, `blast_contaminants`,
   `rename_and_orient_hap2`. Each runs once for all haplotypes (or has its own
   `_hap2` step), so keep-latest never drops a haplotype.
5. fastga kept dir: delete the untracked intermediates `*_add_NM.paf`, `*_add_NM.delta`,
   `*.1aln`, `tmp`, `tmp2`; plan `("gzip", paf)` for `*FastGA.paf` (fastga's
   tracked `paf` output, fastga-stats' input — keep it, compressed). The
   gzip branch in `run_cleanup` today runs `pigz *.fa` per parent dir; change
   it to pigz exactly the planned files of that dir (`shlex.quote`d), still
   one bsub job per dir. Same caveat as the pretext_to_asm `.fa.gz` today: a
   reopened ticket's recorded `paf` path no longer exists — `gunzip` it
   before re-running fastga-stats.
6. `_BUSCO_SCRATCH_GLOBS`: also match `*/run_*/<scratch>` (the
   `busco_out/run_*` layout).

Tests: one case per item in `tests/test_cleanup.py` on a tmp workdir with a
hand-written `runs.jsonl`.

## Cut (do by hand / not now)

- Legacy loose files at a step-dir root: only RC-4565 lpTriDicc2
  (`rename_and_orient/`, ~85 GB incl. FastK) and GRIT-1374
  (`find_reference/`, 0.4 GB). `rm` them by hand; no code path for two
  tickets from the pre-run-dir layout.
- FastK `rglob` over the whole workdir: only needed for that legacy layout.
- Canonical guard via `find_canonical_*`: needs a context per done ticket;
  item 2 makes kept == canonical within a step.
- `*_hr.pretext` (35 GB): team decision.
- `busco5/`, `pretext_to_asm_micro/`, `racetest_*`: delete by hand.
- Rescan already-cleaned tickets: run `grit cleanup --include-cleaned` once
  after the fix.
