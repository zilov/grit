# Tiny TODOs — done

Closed items moved from `TODO/tiny.md`, oldest first.

---

- [x] **`grit reopen -t RC-XXXX`** — set ticket status back to active after it's been
  marked done (currently requires manual JSON edit in `~/.grit/registry.json`).
  One-liner: `registry.find_ticket(ticket_id)["status"] = "in_curation"` + save.

- [x] **`grit summary`** — show ticket counts from registry.json grouped by status
  and time period (done this week / month / quarter). Read-only, no new data needed.

- [x] **Sex chromsome count off when some sex-chromsome unlocs are in genome ** — genome with 30 autosomes + ZZ and 10 Z unlocks `Sex chromsomes: ZZZZZZZZZZZZ`.

- [x] **Status: runs count inflated 2x** — runs.jsonl writes one entry on
  `start` (status=started) and one on `finish` (status=success/failed).
  `step_counts` in `status.py` counts both, so a single run shows as 2.
  Fix: count only terminal entries (`success` or `failed`) per step,
  or count unique `run_dir` values instead of raw lines.

- [x] **Any step's `--untracked` run becomes canonical once it finishes** —
  root cause: `RunTracker.start(untracked=True)` wrote `status="untracked"`,
  but `RunTracker.finish()` had no idea the run was untracked and always
  overwrote it with `status="success"/"failed"` — since `_untracked_dirs()`
  keys off the *last* record per `run_dir`, the finish record always won,
  silently promoting the untracked run to canonical (this is what corrupted
  `pretext-to-asm`'s canonical resolution after a `post-curation --untracked`
  run, and what made `blast-contaminants -t RC-4896 --untracked` show up as
  `fa(1,2)` canonical in `grit status`). Fixed by threading `untracked=...`
  into `finish()` (and the bsub `-Ep` epilogue path via `_state-update
  --untracked`) so it keeps writing `status="untracked"` instead of
  clobbering it — `grit untrack --undo` still works (and now also promotes a
  run that was `--untracked` from the start, not just one marked untracked
  after the fact, using the outputs its own finish() call recorded).

- [x] **Generalize `--untracked` to all steps** — done: `GritCommand` injects
  `--untracked/-u` for every step (same pattern as `-t`/`--print-only`), and
  all 16 `tracker.start()` call sites pass `untracked=ctx.untracked`. The
  `finish()` calls that don't take it are the recovery/promotion paths
  (`_refresh_pending_jobs`, `_resolve_gone_job`, `status`'s bjobs fallback,
  `sex_matcher`'s resubmit guard, `retrack`), which only act on records with
  `status="started"` — an untracked run is written as `status="untracked"`
  from the start, so it never reaches them. Known limitation: for the same
  reason `record_job()` finds no `"started"` record to patch, so an untracked
  bsub run stores no `job_id` and can't be recovered via bjobs.

- [x] **Canonical went backwards: a fresh `pretext-to-asm` left `chr list`
  canonical on the older `rename-and-orient` run (RC-4833)** — the newest
  `pretext_to_asm` run recorded only `hap1_fa` in its registry `outputs`,
  even though its run dir held the chromosome list and haplotig FASTA on
  disk. `_latest_tracked_output()` compared *recorded* paths only, so that
  run simply dropped out of the chr_list comparison and the stale
  `rename_and_orient` output won — canonical moving backwards in time with
  nothing in `grit status` to explain it. Fixed in `_step_output()`
  (`grit/utils/helpers.py`): when a pool step's latest successful run has no
  matching output key, its latest run dir is re-globbed with that step's
  `_OUTPUT_SPECS` (recurate steps via `_output_specs_for_hap`) before the
  step is skipped. `_canonical_mark()` in `status.py` now also credits a
  canonical file sitting in the row's own run dir, so the step-history
  "Canonical" column agrees with the canonical-files table.

- [x] **Validate the AGP has a `primary` tag for `primary` + `combine_for_curation`
  tickets** — a single-hap (`primary`) assembly curated in a combined window
  needs the primary sequences tagged as such in the AGP; without the tag
  pretext-to-asm can't tell the primary assembly apart from what was merged
  into the map, and the run produces a wrong/empty primary FASTA instead of
  failing. Add a pre-run check on the AGP picked up by
  `_run_pretext_to_asm_core` (gate it on `is_single_hap(ctx) and
  ctx.combine_for_curation`): if no `primary` tag is present anywhere in the
  file, fail before submitting anything, with a message telling the curator to
  tag the primary scaffolds in PretextView and re-export the AGP.

- [x] **`pretext-to-asm-recurate`: fail when pre-existing unlocs lost their
  `unloc` tag** — on a second curation round the scaffolds carried over from
  the first round already have "unloc" in their names, but the tag itself has
  to be re-applied in PretextView; curators forget, and the recurated assembly
  silently promotes those unlocs to normal scaffolds. `grit status`'s recurate
  tip already says "don't forget to tag old unlocs" (`status.py`), so turn the
  reminder into a check: in the recurate step, scan the input AGP for SUPER
  entries whose name contains `unloc` but which carry no `unloc` tag, and fail
  with the list of offending scaffolds plus a tip to re-tag them and re-export
  the AGP. Implemented against the real PretextViewAI AGPs in
  `~/curations/work/*/*.agp_1`: the carried-over unloc name lives in the
  *component* column (6), not the object name (1, always `Scaffold_N`), and the
  `Unloc` tag is per row in columns 10+ — so the check scans components, not
  object names.

- [x] **Show reference info in `grit status -t`** — the ticket's reference
  (as picked up / produced by `find-reference`) isn't surfaced anywhere in
  `grit status -t RC-XXXX`; the curator has to dig through the run dirs to
  see which reference was used. Add it to the status output (name/path of the
  selected reference, and whether one was found at all).

- [x] **`microchromosome-combine` can pick up the wrong AGP** — `pretext-to-asm`
  writes an AGP next to every curated FASTA it produces, so a run dir can end up
  holding several `{tol_id}*.agp*` files. The curator then copies the curated
  *small merged* AGP into the same `microchromosome-second-shot` run dir, and
  `_run_pretext_to_asm_core` (called with `agp_search_dir=second_shot_dir` and no
  `agp_glob`) globs `{tol_id}*.agp*` and takes `agp_files[0]` — an unsorted,
  arbitrary match that can be a pretext-to-asm-generated AGP instead of the
  curated one, so the combine step silently runs on the wrong AGP. Fix: give the
  curated small merged AGP its own directory (e.g.
  `{second_shot_dir}/curated_small_agp/`) — create it in
  `microchromosome-second-shot`, point the `scp` tip printed by that step and by
  `grit status` at it, and have `microchromosome-combine` pass that dir (plus a
  narrow `agp_glob`) to `_run_pretext_to_asm_core`. While there, make the AGP
  pick deterministic (sort, and fail loudly on more than one match) rather than
  `agp_files[0]`.

- [x] **`microchromosome-second-shot` output globs don't match what the script
  actually writes** — `_OUTPUT_SPECS` in
  `grit/steps/pre_curation/microchromosome_second_shot.py` was inferred from
  `microchr_second_shot_curation.py`'s docs and never checked against a real run
  (see the `# Confirm these globs` comment). A real run (RC bGraRel1,
  `microchromosome_second_shot/2026-08-13T13_06_35/`) writes everything into a
  `{tol_id}/` **subdirectory** of the run dir, with different names:

  | tracked key | current glob | real file |
  |---|---|---|
  | `hap1_large_fa` | `*.hap1.large.fa` | `bGraRel1/bGraRel1.hap1.1.primary.curated.large.fa` |
  | `hap1_large_chr` | `*.hap1.large.chr_list.csv` | `bGraRel1/bGraRel1_hap1.large.chr_list.csv` (underscore, not dot) |
  | `merged_small_fa` | `*_curated_small_merged.fa` | `bGraRel1/bGraRel1_curated_small_merged.fa` |

  `collect_outputs()` globs non-recursively, so every spec misses and the step
  finishes "success" with no recorded outputs. `microchromosome-combine` then
  falls back to its hand-built `second_shot_dir / f"{tol_id}.hap1.large.fa"`
  paths and `combine_curated_micros.py` dies with
  `FileNotFoundError: .../2026-08-13T13_06_35/bGraRel1.hap1.large.fa`.
  Fix: point the second-shot `_OUTPUT_SPECS` at `{tol_id}/…` with the real
  patterns (`{tol_id}/*.{hap1}.*.curated.large.fa`,
  `{tol_id}/*_{hap1}.large.chr_list.csv`,
  `{tol_id}/*_curated_small_merged.fa`), check whether
  `hic/pretext_maps_processed/*hr.pretext` (and the `scp` tip built from it)
  also sits under that subdir, and update `microchromosome-combine`'s own
  merged-small glob, `large_glob_specs`, and every
  `second_shot_dir / f"{tol_id}.…"` fallback to match — plus fail loudly when a
  required input is missing instead of handing a non-existent path to the
  external script. Also note the `.large.fa`/`.small.fa` names carry the
  hap-suffix token (`.1.primary.`) from the unmerged `add-hap-suffix-handling`
  branch the step's `_SECOND_SHOT_SCRIPT` TEMP comment mentions — confirm the
  final naming before pinning the globs.

- [x] **`curationpretext`: use `-N` instead of `--email`** — `hic-remapping`
  passes the curator's address as `--email {ctx.email}`, which the pipeline
  accepts but never notifies on, so no mail ever arrives. `-N <addr>` is
  nextflow's own notification flag and works as expected. Change the flag in
  `grit/steps/post_curation/hic_remapping.py` (and the `--email` mentions in
  `grit/config/sanger_template.yaml` / the tests asserting on the rendered
  command).

- [x] **`busco-curated`: add `module load grit`** — singularity is available in
  the `grit` module, so the step should load it like the other module-based
  steps (`module_cmd(...)` in `grit/utils/modules.py`) instead of relying on
  singularity already being on PATH.

- [x] **`grit status`: name the cluster when bjobs can't see a job** — a run
  submitted from `farm22` and viewed from `tol22` (or the reverse) reads as
  `Job <N> is not found`, so its row said `unknown (gone)`. That reads like a lost job.
  It now says `unknown (job on <cluster>)` whenever the record's `cluster`
  differs from `lsf_cluster()`. It is a display change only: the record stays `started`.

- [x] **Emails arrive with no content** — nextflow pipes `-N` mail to
  `sendmail -t` without `-i`, so exim ends the message at a line holding a single
  ".". A long command line pushes the HTML part to quoted-printable, whose
  wrapping leaves "implied." 's dot alone on a line: the HTML is cut after the
  licence comment and Outlook shows an empty mail. `curationpretext.sh` puts
  `grit/scripts/mail/sendmail` (`sendmail -i`) first on PATH.

- [x] **`finalize-qc`: run `busco-curated`** — finalize-qc already runs `qv`
  when `merquryk/` is missing (`grit/steps/post_curation/finalize_qc.py`); do
  the same for `busco-curated`, so the curated assembly's BUSCO comes out of the
  same finalize-qc call instead of needing a separate step. Lineage:
  `run_busco_curated(ctx)` already falls back to the YAML's `busco_lineage`
  (raises `UsageError` when there is none). Finalize-qc should catch that and
  skip BUSCO with a warning, not fail. `busco-synteny` still requires
  `--lineage`; give it the same fallback. Done: `_run_busco_if_missing()` in
  both finalize-qc paths; `busco-synteny` falls back to the YAML too.

- [x] **BUSCO lineage must exist under `_BUSCO_LINEAGES`** — check that the
  lineage (flag or YAML `busco_lineage`) is a dir under
  `/lustre/scratch122/tol/resources/busco/latest/lineages` before submitting;
  the YAML may say `odb10` while `latest/lineages` holds `odb12`. Done:
  `resolve_lineage()` in `busco_curated.py`, shared with `busco-synteny`; a
  missing lineage is a `UsageError` listing the same clade's installed ones
  (finalize-qc turns it into a skip warning). Skipped under
  `--dry-run`/`--print-only`. `latest` (2026-06-16) holds odb10, odb12 and odb12.2.

- [x] **`grit status`: BUSCO curated summary line** — when `busco-curated` has
  run, show one line under QV/completeness, e.g.
  `BUSCO curated (mollusca_odb10): C:99.8%[S:99.0%,D:0.7%],F:0.1%,M:0.1%,n:1367,E:13.6%`.
  The lineage is in the file name, `short_summary.specific.<lineage>.busco_out.txt`.
  It's the `C:...` line of the run's `short_summary.specific.*.txt`, which is
  already tracked as `tracker.get_output("busco_curated", "summary")`. Read it in
  `collect_results()` (`grit/utils/result_parsers.py`, next to the QV block)
  and print it in `grit/utils/output.py` after QV. Show nothing if the step
  never ran. `E:` only appears in newer BUSCO versions, so print the line as-is
  rather than parse its fields. Done: `busco_summary`/`busco_lineage` on
  `CurationResults`.

- [x] **`finalize-qc`: submit `busco-curated` before QV/completeness** — QV
  blocks on `kmer_completeness.bash`'s `bsub -K`, so BUSCO only got submitted
  after QV finished (and never, if QV raised). BUSCO is fire-and-forget, so
  submit it first and let both run in parallel. Done: both finalize-qc paths.

- [x] **`hic-remapping` still skips after `grit untrack` of the latest run** — RC-3290
  (gfRusGrai3): `grit untrack -r a2c4b669` left the older run f2aea6ab
  (`2026-09-24T15_06_12_primary`) as the latest tracked one, and its map is still newer
  than the canonical FASTA (`pretext_to_asm/2026-09-24T15_00_51`), so `hic-remapping`
  printed "up to date — skipping". Only `rm -r` of that run dir made it submit. A curator
  who wants a fresh map has no grit way to get one short of `--assembly`.
  Not a bug: untrack works, the older map really is newer than the FASTA. Done:
  `hic-remapping --force` drops the up-to-date check (not the in-flight one), and the
  skip message points at it.

- [x] **`rename-and-orient --hap2` never reaches hap2** — RC-5369 (ilEudTrun2): `--hap2`
  always resubmitted hap1, then looked for hap1's mapping table in the newest run dir —
  the hap1 run it had just submitted, with no table yet — so it told the curator to re-run
  after hap1 finished, and every re-run did the same. Fixed: `--hap2` uses the table of
  hap1's latest finished run and submits hap2 only; hap1 is submitted only when it has no
  finished run, and nothing while hap1 is in flight.

- [x] **`rename-and-orient`: `command not found` in the bsub job** — jm82, ilAspOchr2.2
  (tol22, job 280278), run dir
  `/lustre/scratch122/tol/data/5/7/8/9/5/e/Aspitates_ochrearia/working/jm82_curation/ilAspOchr2.2/rename_and_orient/2026-11-13T10_18_25`:
  `e_rename_and_orient` says `line 8: rename-and-orient: command not found`, exit 127.
  Cause: grit is installed with `uv tool install` (README), and uv tool only links the
  *installed package's own* entry points into `~/.local/bin` — `grit`, not
  `rename-and-orient`. The pyproject dependency is installed, and its script lives in
  `~/.local/share/uv/tools/grit/bin/rename-and-orient`, but that dir is never on PATH; the
  `grit` module (spack) doesn't provide it either. So `shutil.which()`
  (`rename_and_orient.py:78`) finds nothing and the bare name goes into bsub. It works for
  dz11 only because of a stray, separately installed `~/.local/bin/rename-and-orient`.
  uv has no "expose all dependencies' scripts" option — only an explicit
  `--with-executables-from pkg,...` list, which every curator would have to reinstall with.
  Fix: at CLI entry, prepend grit's own venv `bin/` to PATH —
  `os.environ["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"`.
  Then `shutil.which` finds every dependency's script, bsub jobs inherit it (LSF copies the
  submit env), and it works for `uv tool`, `uv sync` venvs and `grit-dev` alike.

- [x] **`pretext-to-asm-recurate`: untagged unloc names are a hard error** — jcc, icMogGeog1:
  `_check_unloc_tags` refused an AGP listing `SUPER_Y_unloc_*_HAP1` with no `unloc` tag, but
  the curator had placed those unlocs into chromosomes on purpose, after seeing on the remapped
  map where they belong. A warning alone would scroll away under pretext-to-asm's output.
  Fixed: on a tty the list is logged as a warning and the curator confirms with `y` (`[y/N]`;
  N stops with the re-tag hint); without a tty it still fails as before.

- [x] **`hic-remapping`: `TERM_MEMLIMIT` on a very large genome** — dz11, aIchAlp3 (26 Gb hap1,
  tol22, job 345883), run dir
  `/lustre/scratch122/tol/data/9/7/0/0/3/7/Ichthyosaura_alpestris/working/dz11_curation/aIchAlp3/hic_remapping/2026-11-16T19_39_28_hap1`:
  `CRAM_FILTER_MINIMAP2_FILTER5END_FIXMATE_SORT` was killed at 60 GB on its second (last)
  attempt, while the minimap2 index alone is 54 GB. curationpretext 1.5.1's `base.config`
  sizes that step by `reference.size()` but the input is named `ref`, so it gets 30 GB ×
  attempt on any genome (to report to dp24). Fixed: `hic-remapping --high-mem` adds dp24's
  `very_large_resources_1_5_0.config` (copied to `grit/config/steps/hic_remapping_high_mem.config`),
  whose `maxRetries = 2` gives that step a third attempt at 90 GB.

- [x] **`qv` wrote straight into the curated dir; `finalize-qc` left nothing in its run dir** — the
  module's `kmer_completeness.bash` found the curated dir itself (speciesops) and built `merquryk/`
  there, and grit discarded its output, so a failed QV left no log in the workdir. Fixed: grit
  ships `grit/scripts/kmer_completeness.sh`, run in `workdir/qv/<ts>/` with its output in
  `kmer_completeness.log`; results are copied to `curated/merquryk/` on success. `finalize-qc`
  tees the console (logs included, via `tee_console()`) into `finalize_qc.log` in its run dir.

- [x] **Usage examples use a broken ticket** — README/CLAUDE.md show
  `grit setup -t RC-1234`; a postdoc ran it literally and setup fails
  (`ihPseVibu3...haplotigs.decontaminated.fa.gz has unexpected header
  '>hap_tig00000005_1_1'` — upstream decontamination never renamed contigs).
  Replace the example ticket with RC-2345, which sets up cleanly.

- [x] **fastga draws an alignment overview PDF** — like `rename-and-orient
  --plot-alignments`, write `<prefix>_FastGA.alignments_overview.pdf` next to
  `*_FastGA.paf`. Blocked on a `--plot-only` mode in rename-and-orient (no
  `--fasta`, no renamed FASTA written); then the fastga bsub job calls
  `rename-and-orient --plot-only --paf ...` (via `shutil.which`, like
  `rename_and_orient.py`) after the FastGA script, with a lower `--min-coverage`
  (e.g. 0.1) so weakly matched chromosomes still show, and bumps the
  `rename-and-orient[plots]` pin. A plot failure must not fail the job. Track
  the PDF in `_OUTPUT_SPECS` (scp tip) and add a dry-run placeholder.
- [x] **`setup --workdir` must be on lustre** — run history is moving to an
  append-only `<workdir>/.grit/runs.jsonl` appended by bsub epilogues from
  several hosts; O_APPEND is atomic across lustre clients but loses records on
  NFS. `_check_workdir_override` refuses a path whose longest `/proc/mounts`
  prefix is not lustre (skipped under `--dry-run`).

- [x] **B chromosomes on their own line** — the "Curation Results" panel
  (`print_curation_results()` in `grit/utils/output.py`, shown by `grit status`
  and at the end of finalize-qc) should print B chromosomes as a separate line,
  `B chromosomes: B1B2B3` (IDs concatenated, no separator) — the format the Jira
  form takes, for the future Jira integration. Today `parse_chromosome_list()`
  (`grit/utils/result_parsers.py`) has no B case: a `B1` chrom ID matches no
  `[XYZW]` and is counted as an autosome. Split them out (chrom ID `^B\d+$`,
  case-insensitive), keep them out of the autosome count, and add a
  `CurationResults.b_chromosomes` field; omit the line when there are none.
- [x] **`grit init` repeats the completion prompt** — once `~/.bashrc` has the
  grit completion line, `init` skips the question and the "Already in
  ~/.bashrc." message (`init.completion_enabled()`).
- [x] **Tab completes paths** — `find-reference --local`, `fastga`/`busco-synteny
  --reference` and `blast-target --headers` were plain text options, so bash
  completion offered nothing; they are `click.Path()` now.

- [x] **finalize-qc publishes a stale Hi-C map silently** — RC-4924 published to NFS a hap1 map
  built from an older assembly while a newer canonical FASTA existed. Fixed: `_copy_map` logs a
  warning naming both files when the map predates the FASTA (reusing `hic_remapping._fasta_newer`),
  and still copies; skipped under `--print-only` and for an explicit map override.

- [x] **Recuration for hap2** — `pretext-to-asm-recurate --hap2` /
  `post-curation-recurate --hap2` were recorded as not ready for real use. Traced
  end to end against the names pretext-to-asm really writes for a hap2 map
  (`{tol_id}.hap2.1.primary.curated.fa` / `.chromosome.list.csv`, unprefixed
  `{tol_id}.1.haplotigs.fa`): it picks hap2's own AGP (`recurate/{tol_id}*hap2*.agp*`)
  and canonical FASTA, tracks under `pretext_to_asm_recurate_hap2`, merges hap2's
  own haplotigs, its outputs become canonical for hap2 only, and hic-remapping
  (`--hap 2`) and finalize-qc use them. The one bug: on a single-hap ticket
  `--hap2` was not refused — `--dry-run` recorded a fake `alternate` run as success
  and the real path crashed in `find_canonical_fa`; it now raises `UsageError` via
  `refuse_hap2_on_single_hap()` first. Tutorial 4 recurates hap2 again and the
  status recuration tip mentions `--hap2`.
