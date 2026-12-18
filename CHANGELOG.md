# Changelog

All notable changes to this project are documented in this file.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

## [0.7.0] - 2026-12-18

### Added

- **After upgrading, run `grit init` once**: it moves each ticket's step history from the registry into its workdir's `.grit/runs.jsonl` (done tickets also to `~/.grit/history/`), and prints how many tickets moved and the registry size before and after. Running it again changes nothing. Until then, commands stop with "Run `grit init` once to migrate step history to v0.7.0".
- `--user/-U USERNAME` works on a colleague's ticket in their workdir, without touching any registry. `grit status -t X -U alice` only reads (no bjobs sweep); `grit <step> -t X -U alice` writes tracked runs into her history (warns first, keeps files group-writable with umask 002), and `untrack`/`retrack` take it too. `grit status -t` gets a **By** column once someone other than the owner has run a step. `setup`, `--dry-run` and `done`/`reopen`/`remove`/`cleanup` refuse it. The bjobs sweep now skips jobs another user submitted. See `TODO/done/65_cross_user.md`.
- `-U` is now optional: a ticket that isn't in your registry and has a workdir under exactly one colleague (`working/<them>_curation/<tol_id>`) is theirs. `grit status -t X` just shows it; a step, `untrack` or `retrack` asks `X is alice's ticket. Write to their history? [y/N]` first, and without a terminal refuses with "add -U alice". Several colleagues' workdirs → pick one with `-U`. `setup` never looks. Use the RC ticket ID, not the ToL ID, for a colleague's ticket. See `TODO/done/69_auto_detect_owner.md`.
- `grit fork -t X -U alice --workdir PATH` copies her ticket's step history into a new folder of yours, so you can debug on her data while her ticket moves on: canonical files resolve to hers until one of your runs replaces them (in your copy only), finalize-qc copies into `PATH/curated/` instead of the real release and NFS map dirs, and `pp` is refused. Her files are only read.
- `grit setup --workdir PATH` sets up a ticket in a new directory of your choice (e.g. for training) instead of `working/<user>_curation/<tol_id>`; every later command uses it.
- More than two curated haplotypes (polyploids, e.g. RC-4924): pretext-to-asm's `hap3`, `hap4`, … files (one per `HAPn` tag painted in PretextView) are now tracked, resolved as canonical, shown by `grit status` and copied by `finalize-qc` (FASTA, haplotigs, chromosome list, and the Hi-C map when there is one). finalize-qc ends with a reminder that QV/BUSCO cover hap1/hap2 only and that Jira *Curated haplotypes* must be set by hand before `grit pp`.
- `grit fastga` also writes `<prefix>_FastGA.alignments_overview.pdf` next to the PAF (rename-and-orient `--plot-only`, `--min-coverage 0.1`), shown in the `grit status` scp tip. A failed plot only prints a warning; the job still succeeds or fails on FastGA alone.
- `hic-remapping --hap N` (repeatable) remaps haplotype N, tracked as `hic_remapping_hap{N}`; `--hap 3 --hap 4` does not imply hap1, and `--hap2` adds hap1 and hap2 to any `--hap`.
- `finalize-qc --hap-level N=chromosome|scaffold` (repeatable, `1=scaffold` allowed) replaces `--hap2-level`, which still works as a hidden alias. At most two haplotypes go out at chromosome level: hap1, plus any other with a Hi-C map (confirmed with `y`); with more candidates finalize-qc stops and asks for `--hap-level`.

### Changed

- Tab completes file paths after `find-reference --local`, `fastga --reference`, `busco-synteny --reference` and `blast-target --headers`.
- `grit init` no longer asks about Tab completion (or prints "Already in ~/.bashrc.") when `~/.bashrc` already has the grit completion line.
- Step history moved out of `~/.grit/grit_registry.json` into each workdir's `.grit/runs.jsonl` (append-only, one line per record, group-writable), so job epilogues on compute nodes no longer race the curator's commands and lose records. Every record now carries `user` and `grit_version`. `grit done` archives the history to `~/.grit/history/<ticket>.jsonl`, read when the workdir is gone, and records `done_at`. See `TODO/done/68_run_history_in_workdir.md`.
- `grit setup --workdir` refuses a path that is not on lustre.
- Requires `rename-and-orient[plots]>=1.4.0` (for `--plot-only`).
- `grit pp` compares Jira "Chromosome list files" with the number of non-empty curated chromosome lists over every haplotype, not just hap2's.
- A YAML with haplotype keys beyond `hap2` (`hap3:` …) is refused at context build (`UnsupportedAssemblyTypeError`).
- `hic-remapping` resolves the input FASTA before recording the run, so a haplotype with no FASTA no longer leaves a `started` record behind.
- Usage examples (README, `docs/examples.md`, `grit init`'s closing hint, tutorial 0) use ticket `RC-2345` instead of `RC-1234`, which fails `grit setup` on its draft haplotigs header.
- hap2 recuration is ready for real use: checked end to end against the file names pretext-to-asm really writes for a hap2 map (`{tol_id}.hap2.*`); it reads hap2's own AGP and FASTA, its outputs become hap2's canonical files only, and hic-remapping and finalize-qc pick them up. Tutorial 4 recurates hap2 after hap1, and the `grit status` recuration tip mentions `--hap2`.

### Fixed

- `grit cleanup` frees what it used to leave on done tickets: FastGA db files (`.bps`/`.gix`/`.1gdb`) in kept run dirs; fastga's `*_add_NM.paf`/`*_add_NM.delta`, `*.1aln`, `tmp/` and `tmp2/` (DotPrep's `.coords`/`.coords.idx`/`uniqueAnchorFiltered*.delta.gz` stay for Dot; its `*FastGA.paf` is gzipped — `gunzip` it before re-running fastga-stats on a reopened ticket); older run dirs of `microchromosome_second_shot`, `microchromosome_combine`, `pretext_to_asm_recurate[_hap2]`, `blast_contaminants` and `rename_and_orient_hap2`; and BUSCO scratch under `busco_out/run_*/`. The kept run dir is now the latest successful one (else the last dir on disk that is not `untracked` or `started`), so a later failed or untracked run is never kept over it. Each gzip job compresses exactly the planned files of its dir. `grit reopen` now clears `cleaned_up`, so a re-done ticket is cleaned again. Run `grit cleanup --include-cleaned` once to catch already-cleaned tickets. See `TODO/done/70_cleanup_gaps.md`.
- **B chromosomes are no longer counted as autosomes**: the Curation Results panel (`grit status`, end of finalize-qc) shows them on their own line, `B chromosomes: B1B2B3`, the format the Jira form takes. RC-5574 had read 22 autosomes for 18 plus B1–B4.
- A `hap3` pretext-to-asm file could pass the "no haplotype token" filters and be picked up as hap1's (or a single-hap ticket's) FASTA, chromosome list or AGP.
- `finalize-qc` warns, naming both files, when a haplotype's Hi-C map is older than its canonical FASTA (RC-4924 published a hap1 map built from an older assembly); it still copies the map.
- `pretext-to-asm-recurate --hap2` / `post-curation-recurate --hap2` on a single-haplotype (primary) ticket now stop with a usage error before anything is tracked; under `--dry-run` they used to record a fake `alternate` recurate run as a success, and for real they crashed with a traceback.

## [0.6.4] - 2026-11-17

### Added

- `hic-remapping --high-mem`: adds dp24's high-memory resources config to curationpretext (more memory, a third retry), for runs killed by `TERM_MEMLIMIT`.

### Changed

- `rename-and-orient` now plots by default (`--no-plot-alignments` to skip): hap1's run writes `<prefix>.alignments_overview.pdf` (rename-and-orient 1.3.0, with matplotlib), and `grit status` prints an scp tip to download it. hap2 runs from hap1's mapping table, so it has no PAF and no plot.
- `qv` runs in its own run dir, `workdir/qv/<ts>/`, and copies the MerquryFK results (and `merqury.out`/`merqury.err`) to `curated/merquryk/` only once both `.qv` and `.completeness.stats` exist; the script's output goes to `kmer_completeness.log` there instead of being discarded. It runs grit's own `grit/scripts/kmer_completeness.sh` (the module's `kmer_completeness.bash` minus `speciesops`, taking the ticket's curated and draft dirs; the copied k-mer db is removed even when MerquryFK fails).
- `finalize-qc` writes everything it prints, log lines included, to `finalize_qc.log` in its run dir.
- `pretext-to-asm-recurate` no longer refuses an AGP whose unloc-named scaffolds carry no `unloc` tag: it lists them and asks `[y/N]`, since a curator may place unlocs into chromosomes on purpose from the remapped map. Without a tty it still fails.

### Fixed

- `rename-and-orient` jobs failed with `command not found` for curators who installed grit with `uv tool install`: uv links only `grit` into `~/.local/bin`, not its dependencies' scripts. grit now puts its own venv's `bin/` on `PATH` at startup.

## [0.6.3] - 2026-11-10

### Fixed

- `rename-and-orient --hap2` never ran hap2: it resubmitted hap1 every time, then looked for hap1's mapping table in that new, unfinished run and told the curator to re-run after hap1 finished. Once hap1 has a finished run, `--hap2` now submits only hap2 with that run's mapping table; while hap1 is still running it submits nothing.

## [0.6.2] - 2026-11-09

### Added

- `hic-remapping --force` remaps even when the Hi-C map is newer than its canonical FASTA (e.g. after `grit untrack` of the newest run left an older map that still counts as up to date); the skip message now mentions it.

### Changed

- `hic-remapping` runs curationpretext with nextflow `cleanup = true` (`grit/config/steps/hic_remapping_nf.config`), so the pipeline's intermediate `work/` files are deleted once it succeeds. `--keep-work` keeps them.
- Steps no longer call Jira on every run: the ticket's YAML path, release version and telomere motif are stored in the registry on the first Jira read and reused. `setup` and `pp` always read Jira; `grit --print-only setup -t <ticket>` picks up a Jira edit without touching anything else.

## [0.6.1] - 2026-11-06

### Added

- `finalize-qc --hap2-level chromosome|scaffold`. Without it, finalize-qc guesses hap2's level from whether hap2 has a Hi-C map and the curator must confirm with an explicit `y` (`[y/N]`; N stops so it can be rerun with the flag).
- `grit pp` checks the Jira "Chromosome list files" field against the hap2 curated chromosome list and refuses to run when they disagree (1 with a non-empty hap2 list, or 2 with an empty one), printing the command that fixes it.

### Fixed

- A hap1/hap2 ticket where only hap1 was curated no longer publishes hap2 at chromosome level: finalize-qc copied the hap2 chromosome list pretext-to-asm always writes, and post-processing publishes any non-empty list as chromosome level. A scaffold-level hap2 now gets an empty list.
- `finalize-qc` submits `busco-curated` before the blocking QV run instead of after it.

## [0.6.0] - 2026-10-27

### Added

- `grit blast-target -t RC-1234 --headers X`: blasts chosen draft scaffolds from `original.fa` (a comma-separated list or a file of headers, any haplotype) and writes a taxonomy table and a BED marking each KEEP/REMOVE/NO_HIT. Canonical is not changed.
- `-t` accepts a ToL ID as well as a ticket ID on every step and on `status`/`untrack`/`retrack`/`done`/`reopen`/`remove`; a ToL ID that is ambiguous after a re-release is refused with the candidates.
- Bash tab completion of `-t` (ticket and ToL IDs from the registry). `grit init` offers to add the completion line to `~/.bashrc`.
- `busco-curated` / `busco-synteny`: `--lineage` defaults to the ticket YAML's `busco_lineage`. `finalize-qc` runs `busco-curated` when there is no finished or in-flight run (`--lineage` passes through), and `grit status` shows the BUSCO curated score under QV.

### Changed

- `grit cleanup` keeps only the latest `busco_curated` / `busco_synteny` run, and in it drops `busco_downloads/`, BUSCO's `logs/` and the per-gene `run_*/` dirs, keeping the short summaries and `full_table.tsv`.
- README: single https install via `uv`, `grit init` before the tutorial.

### Fixed

- The release version is taken from the ticket's Jira `release_version` field instead of the YAML (where it never was), so a v2 ticket no longer writes v1-named files into `assembly/curated/<tol>.1/`. A v2+ ticket gets its own workdir, `<user>_curation/<tol>.<v>/`, and so its own step history; v1 workdirs are unchanged. `pretext-to-asm` and `pretext-to-asm-recurate` now pass `-o <tol>.<v>.fa`, so their output files carry the release version instead of always `.1`.
- `blast-contaminants` quotes the species name passed to the lineage script: a two-word species reached it as its genus alone, which could resolve to the wrong phylum and mark every real hit as contamination (#12).
- `finalize-qc` no longer publishes a single-hap ticket's empty haplotig placeholder as `all_haplotigs` when post-processing expects `additional_haplotigs`.
- `hic-remapping -N` mail no longer arrives with its HTML body cut off.
- BUSCO fails before submitting when the lineage is not installed, listing the clade's installed lineages.
- A missing reference in `busco-synteny` / `fastga` is a usage error with the `find-reference` tip, not a traceback.
- `busco-synteny` runs inside its run dir, so BUSCO output no longer lands in the launch dir.
- The untrack message names the latest tracked run instead of claiming a canonical run for steps that have none.

## [0.5.0] - 2026-09-30

### Added

- `grit tutorial`: a guided walkthrough for new curators, run straight after installing. Tutorial 0 (`--scenario overview`) is five text screens on what curation and grit are. Tutorials 1-5 (`basic`, `references`, `canonical-changes`, `recurate`, `other`) are typed lessons that each work one fictional ticket, in an isolated `--dry-run` sandbox: no Jira, LSF, lustre or real registry. Each opens with a "The case" screen, advances only when the learner types the right command (with hints naming the actual mistake), and shows what the step would run on the farm before it runs. `--auto` runs a scenario unprompted and `--all` runs every scenario.
- Every run has a short ID (8 hex characters, derived from its run dir, so older records get one too), shown in a new `ID` column of `grit status -t`'s step history.
- `_run(..., timeout=)` kills the command's whole process group when the timeout expires. There is no timeout by default.
- `setup` creates the recurate AGP dir.

### Changed

- **Breaking:** `grit untrack` and `grit retrack` pick a run by ID with `-r/--run <id|prefix>`; `--step` is gone. A prefix that is unknown or matches more than one run is refused with a list of candidates, and `retrack` refuses a run that isn't untracked.
- **Breaking:** `hic-remapping --hap2` remaps hap1 *and* hap2 (it used to remap only hap2), matching `post-curation` and `rename-and-orient`. It skips a haplotype whose latest run is still in flight, or whose canonical map is already newer than its canonical FASTA, so after a hap2-only change only hap2 is remapped. `--assembly` always remaps hap1.
- A failing command's stderr tail is shown to the curator and logged, instead of only its exit code.
- For a job submitted from another LSF cluster, `grit status` says `unknown (job on <cluster>)` rather than `unknown (gone)`.
- `rename-and-orient` is installed from PyPI.
- The unreachable `validate-files` step is removed.
- Tutorial and install instructions are in the README.

### Fixed

- A run is recorded `success` only when its outputs are on disk. This applies to the bsub epilogue (`_state-update`), `qv` (the MerquryFK wrapper exits 0 whatever happened), `sex-matcher` (which now exits non-zero when there is no `Best_match`) and `pretext-to-asm-recurate` (which now fails when no curated FASTA exists).
- Untracking a finished bsub run no longer gets undone: the next `grit status` bjobs sweep treated the run as pending again and re-recorded it `success`.
- A rejected `bsub` submission finishes the run `failed` instead of leaving it stuck as `started`. So does a `bsub` that exits 0 without printing a job ID.
- The bsub epilogue no longer breaks when `$LSB_JOBEXIT_STAT` is unset, when grit wasn't started from an executable, or when a workdir contains spaces or quotes.
- Canonical resolution: files from an in-flight run never become canonical, and an untracked run never becomes canonical just by being the newest dir on disk. A step's latest run is never swapped for an older run of the same step. A single-hap ticket never resolves hap2 to hap1's file. `rename-and-orient` competes only for its own haplotype, `haplotig-files`' empty placeholder no longer hides real haplotigs, and a stale NFS handle is treated as a missing file instead of crashing.
- `find-reference` output checks point at the reheadered FASTA the step actually writes.
- `pacbio_read_type` from the ticket YAML is used; grit had always passed `hifi` to curationpretext and microchromosome-second-shot.
- A `paternal`/`maternal` (trio) YAML fails with a clear "unsupported" error instead of being mishandled.
- The telomere track in `add-pretext-view-tracks` was never produced (its awk program was mis-escaped), and the failure was masked as success.
- Result parsers log parse failures instead of silently swallowing them.
- `requests`, `biopython` and `pymysql` are restored as dependencies: `GritJiraIssue` needs them, so without them every Jira-backed command failed with `ModuleNotFoundError`.

## [0.4.3] - 2026-09-25

### Changed

- `hic-remapping` submits the curationpretext nextflow head job itself instead of calling `curationpretext.sh`, with the same resources (`oversubscribed`, 1200 MB) and pipeline arguments, and a `_state-update` epilogue like every other bsub step. The run is now closed by LSF the moment the pipeline ends, on the cluster that ran it, so the new Pretext map becomes canonical without anyone having to run `grit status` first. The job runs `grit/scripts/curationpretext.sh` — the module's wrapper without its `bsub` — which resolves `main.nf` inside the job from the wrapper the `grit` module puts on `PATH`, so pipeline version bumps still happen only in the module. Runs submitted before this change are still reconciled through `bjobs` as before.

### Fixed

- `hic-remapping` no longer marks an in-flight run `success` because its `hr.pretext` already exists (the file can be mid-write and the rest of the pipeline still running). A run whose latest record is `started` is reported as in progress, with its job ID, and neither finished nor resubmitted; only a successful run with a map newer than the canonical FASTA is skipped as already done.
- `grit status -t` showed, and offered for download, the previous run's Pretext map right after a `hic-remapping` job finished. The job has no bsub epilogue, so its run is closed by `grit status`: on the cluster that submitted it, `bjobs` reports `DONE`, which the registry sweep skipped and only the step-history table resolved — after the canonical files had already been resolved and printed. The sweep now resolves `DONE` like `gone` (success when the outputs are on disk, never failed), before anything reads canonical files. This applies to every bsub step whose epilogue did not fire.

## [0.4.2] - 2026-09-22

### Added

- `pretext-to-asm` validates the resolved AGP before submitting anything, turning two curator mistakes that used to produce a wrong assembly into an error: a single-hap assembly curated in a combined window with no `primary` tag, and unlocs carried into a recurate round that kept their names but lost their tag.
- The canonical Pretext map is resolved like the other canonical files (`find_canonical_map`), shown per haplotype in `grit status -t`'s canonical-files table and marked `map` in its Canonical column. Only `*normal.pretext` counts — the `hr.pretext` beside it is the curation input and stays on the farm — and a single-haplotype assembly has no hap2 map rather than being handed hap1's.
- `grit status -t` shows which reference `find-reference` resolved, covering every state (not run / running / none found / found / recorded but gone from disk), plus an scp tip for the curated small-merged AGP.

### Changed

- `finalize-qc` ships the canonical Pretext map instead of the alphabetically-last `hic_remapping` run dir's, and `grit status`'s map download tip follows the same resolution. A ticket accumulates one hic-remapping run per recuration round, so the old filesystem pick could publish an older — or an explicitly untracked — round's map to NFS.
- `README.md` lists every command grouped by stage rather than a third of them, stops labelling `--print-only` as the dry run (`--dry-run` is a separate mode, documented beside it), and its project tree shows `config/`, `scripts/` and `docs/`.
- `examples.md` documents the canonical Pretext map and the Reference table in `grit status -t`, corrects the claim that `hic-remapping` never produces a canonical file, and describes the AGP tag checks a curator can now be stopped by.
- The curated small-merged AGP from `microchromosome-second-shot` gets its own `curated_small_agp/` dir, so `microchromosome-combine` can no longer pick up a pretext-to-asm-generated AGP sitting in the same run dir; the pick is sorted and fails loudly on more than one match.

### Fixed

- `grit status` no longer marks running bsub jobs as failed. `bjobs` answers "Job <N> is not found" both for a job LSF has forgotten and for one submitted to a different LSF cluster, and `_check_bjobs` also returned that same answer when it could not reach LSF at all; the registry sweep then wrote a permanent `failed` record for every in-flight run whose outputs had not appeared yet. Three states are now distinguished — an LSF state, `gone` (LSF explicitly has no record) and `unknown` (LSF could not be asked) — each run records the cluster it was submitted to, and absence of output files is read as failure only when the job's own cluster was the one queried. Output files on disk still promote a run to `success` from any host, so a finished job is picked up wherever `grit status` runs.
- `hic-remapping`'s completion is checked against `*normal.pretext` rather than `*hr.pretext`. The two maps are written by separate nextflow processes, so the high-res one can land first and close the step while the map `finalize-qc` actually publishes is still being written.
- `hic-remapping` notifies curators with nextflow's `-N`: `curationpretext` accepts `--email` but never sends anything, so no mail ever arrived.
- `blast-contaminants` loads the grit module before its ruby scripts, which need its gems — without it `remove_contamination_bed` died with `cannot load such file -- bio`. The lineage is also parsed from the last non-empty stdout line, so module chatter can't corrupt it.
- `busco-curated` analyses hap1's canonical FASTA. It used to take the alphabetically last `*.curated.fa` in the pretext-to-asm run dir, which on a dual-hap ticket is hap2's, ignored `blast-contaminants`/`rename-and-orient` output entirely, and on a single-hap ticket could pick a haplotig FASTA.
- `busco-curated` writes its results into the step's own run dir instead of losing them. Its `-o` was given an absolute path, but BUSCO's `-o` is a name — the directory belongs in `--out_path` — so BUSCO stripped the leading slash and recreated the whole tree relative to its cwd, which, with no `cd` into the run dir, was whatever directory the curator submitted from. The step also had no output specs, so the `bsub -Ep` epilogue recorded `success` with no outputs at all and nothing showed the loss.
- `microchromosome-second-shot`'s output specs match the flat layout the script really writes, so `collect_outputs()` stops matching nothing and `microchromosome-combine` stops dying on run dirs that hold all of their inputs. A missing input now fails with what to run instead of handing a non-existent path to the external script.

## [0.4.1] - 2026-09-04

### Changed

- `examples.md` and `recuration-canonical-priority.md` both moved into `docs/`; `examples.md` gained a table of contents and continuous section numbering, and now documents `--dry-run` — flagged as a grit-development mode rather than a curation one — next to the `--print-only` flag its old "Dry run" label was attached to.
- `recuration-canonical-priority.md` rewritten for a curator audience: the per-file-type pools are stated as a table, the differing `--hap2` semantics per command are documented, `post-curation`'s chain now correctly lists `haplotig-files`, the escape hatch names `grit retrack` rather than the `--undo` flag that no longer exists, and the implementation archaeology moved into a short closing section for whoever edits the resolvers. Its flowchart no longer dead-ends at recuration — it now shows the loop back to the contaminant and renaming steps, and marks which nodes actually produce a new canonical candidate.

### Added

- `examples.md` gained a curator-facing summary of canonical-file resolution (which steps change it, the freshest-wins rule, and how to read it out of `grit status`), a section on `untrack`/`retrack`/`--untracked` for undoing a step's effect without re-running the pipeline, a worked example of re-curating an already-curated Hi-C map, and eight worked pipelines annotated with which step owns each canonical file at every point. `find-reference`'s override is documented under its real name (`--local`, not `--local-path`) with a note on when to reach for it, and the rename-and-orient example no longer omits the `grit fastga` run it depends on.

## [0.4.0] - 2026-09-03

### Added

- `pretext-to-asm-recurate` step (with `--hap2`) for a second curation round on an already-remapped pretext map, plus the `post-curation-recurate` composite that chains it with the rest of post-curation.
- `retrack` command to promote an `--untracked` run back to canonical using the outputs its own run recorded.
- `--dry-run` mode: every supported step writes placeholder outputs into an isolated `~/.grit/dry_run/` sandbox instead of running real commands, so step sequencing, tracking and canonical resolution can be exercised end to end without farm/NFS access. `--print-only` takes precedence when both are given.
- `--untracked` flag on every step via the `GritCommand` base class, for running a step without it counting as canonical registry state.
- `rename-and-orient` gained `--mapping-table`, `--min-coverage` and `--plot-alignments`.
- `fastga-stats` as its own synchronous tracked step, decoupled from the `fastga` bsub job, skipping re-computation when results already exist.
- `grit status -t` shows a "Canonical" column marking which run currently owns each output type (`fa`/`hap`/`chr`), a ticket age column, and per-month counts for done tickets; the global status absorbed the old summary.
- `recuration-canonical-priority.md`: curator-facing decision path and flowchart for canonical resolution.
- Registry backups: every write keeps the version it replaces as `grit_registry.json.bak`, plus a once-a-day `grit_registry.<date>.json` snapshot (seven kept).

### Changed

- Canonical file resolution (`find_canonical_fa`/`find_canonical_chr_list`/`find_canonical_haplotigs`) replaced its fixed step-priority tiers with a single flat pool compared by file mtime — whichever qualifying step ran most recently wins. This unblocks chaining `blast-contaminants`/`rename-and-orient` after a recurate round without running `grit untrack` first.
- `fastga-stats` picks its best PAF target by summed non-overlapping alignment coverage instead of the single longest alignment (new `paf_top_targets_by_coverage.py`, replacing `paf_top_targets_add_top_longest.py`); the top-targets table gained a fourth column.
- `blast-contaminants` uses `decon_fasta` instead of `decon_blastBTK`, groups its outputs per haplotype and fails loudly instead of silently producing nothing.
- `rename-and-orient` is resolved as an external dependency at submission time (constraint `>=1.2.2`) rather than assuming a path.

### Fixed

- `blast-contaminants` no longer leaves an empty `alternate/` directory behind for a single-haplotype ticket in `--dry-run`, which the real run never creates.
- A corrupt or unreadable `~/.grit/grit_registry.json` no longer erases every ticket and all step history: reads now fail closed with a `RegistryError` naming the backups to restore from, instead of reading as an empty registry that the next write installs.
- An `--untracked` run no longer becomes canonical the moment it finishes: `RunTracker.finish()` keeps writing `status="untracked"` instead of overwriting it with `success`/`failed`.
- A run whose registry `outputs` were recorded incompletely no longer hands the canonical slot back to an older step — the step's latest run dir is re-globbed with its own `_OUTPUT_SPECS` first, so canonical can never move backwards in time.
- `pretext-to-asm` records its haplotig FASTA and chromosome list for primary (single-haplotype) assemblies, not just hap-prefixed ones.
- `rename-and-orient` tracks its chromosome-list output, not just the FASTA, and writes into its own run dir rather than a shared output dir.
- `fastga` captures every file matched by a multi-match output spec instead of only the last one.
- `fastga-stats` marks its tracker record failed on a script error or missing output instead of leaving it stuck as "started", and fails with a clear message on a stale 3-column top-targets file.
- `grit status` no longer inflates run counts: all records of one run collapse into a single history row, superseded "started" rows are dropped, and cleaned-up tickets count towards the done total again.
- The `--dry-run` sandbox is keyed by ticket ID rather than ToL ID, and single-haplotype tickets no longer leave stray hap2/alternate placeholder files behind.

### Security

- Everything `RegistryManager` writes (the registry, its backup and its snapshots) is created mode 0600 and installed through a temp file named for the writing host and pid, so concurrent writers on different nodes can no longer install each other's partial output through a shared `grit_registry.tmp`.

## [0.3.5] - 2026-08-19

### Fixed

- `sex-matcher` accepts nematode ToL IDs (`n` prefix).

## [0.3.4] - 2026-08-14

### Fixed

- Bundled script paths (`fastga`, `sex-matcher`, `busco-synteny`) resolve correctly when grit is installed as a package rather than run from a clone.

### Changed

- README installs grit as a `uv` tool straight from git, with no local clone needed.

## [0.3.3] - 2026-08-14

### Added

- `examples.md` with end-to-end usage examples: installation, the standard curation workflow, optional steps, and `grit status` / `grit status -t` output.

## [0.3.2] - 2026-08-14

### Added

- Optional `email` field in `grit_curation_config.yaml`. When set, `hic-remapping` passes it to `curationpretext.sh` via `--email`.

### Fixed

- README/CLAUDE.md CLI usage examples now match the actual `-t/--ticket` syntax (`grit setup -t RC-1234`, not `grit RC-1234 setup`).

## [0.3.1] - 2026-08-14

### Changed

- `hic-remapping` passes `--split_telomere true` to `curationpretext.sh`.

## [0.3.0] - 2026-08-14

### Added

- `grit remove` command to permanently delete a ticket.
- `super-to-scaffold` step to report the largest scaffold per super.
- Nextflow `.nextflow*`/`work` scratch cleanup, with the plan documented in `--help`.
- `cleanup` skips tickets already marked done via a `cleaned_up` flag.

### Fixed

- `finalize-qc` and `haplotig-files` now derive haplotig naming and assembly type from what's actually on disk (pretext-to-asm's real output) instead of trusting the YAML, and fail hard on a YAML/disk assembly-type mismatch instead of warning.
- `post-processing` no longer strips the `tola_production` venv from `PATH` or runs `module purge` before sourcing `contamination_screen.conf`, both of which broke downstream tooling.
- `sex-matcher` resolves a stale `started` status instead of blocking forever.
- `setup` accepts `HAP<N>_SCAFFOLD_N` headers (not just `HAPM_`), validates scaffold headers, and tracks `original.fa` freshness.
- `hic-remapping` makes `--hap2` exclusive of `--hap1`.
- `status` resolves `hic_remapping` DONE jobs immediately instead of waiting for `bjobs` to forget them.
- `super-to-scaffold` no longer counts internal gaps as separate pieces, excludes unplaced scaffolds from the report, and correctly finds the combined-window AGP to sum split scaffold pieces.
- Rich markup is escaped in printed `bsub` commands.

### Changed

- README recommends `uv tool install` for a global `grit` command.
- README documents how to update: `git pull && uv tool upgrade grit --reinstall`.
