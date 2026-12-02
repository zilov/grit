# TODO 66: more than two curated haplotypes (polyploids)

## Problem

grit assumes a ticket has at most two haplotypes (`hap1`/`hap2`, or
`primary`/`alternate`). A polyploid can come out of curation with more, and
finalize-qc then publishes only the first two. The rest have to be copied by
hand, and nothing tracks or checks them.

### The real case: RC-4924 (daHomAlpi1, *Homogyne alpina*, curated by sb2)

Read-only look at Jira and lustre, 2026-12-02. Species dir:
`/lustre/scratch122/tol/data/8/2/9/f/5/8/Homogyne_alpina/`.

**Jira / YAML.** The YAML has only `hap1:` and `hap2:` keys (draft
`daHomAlpi1.20260824.hap{1,2}.fa.gz`). Nothing in the YAML names a third
haplotype. Its other keys include `ploidy: tetraploid`, `combine_for_curation: true`,
and `notes: hifiasm was run in hic phasing mode`. Jira labels: `combine_for_curation`,
`tetraploid`. Jira "Chromosome list files" (`customfield_13210`) = **1**.
Jira `curated_haplotypes` = **empty**. Status: Curation QC.

**Curation.** `original.fa` (13.35 GB) is hap1+hap2 concatenated as usual
(`HAP1_SCAFFOLD_*`, `HAP2_SCAFFOLD_*`). In PretextView the curator painted four
haplotype tags into AGP column 11: `HAP1` (30 SUPERs + B1/B2), `HAP2` (32),
`HAP3` (31), `HAP4` (32). The painting reassigns haplotypes: e.g. `SUPER_1_HAP1`
starts with `HAP2_SCAFFOLD_1` and `SUPER_1_HAP3` with `HAP1_SCAFFOLD_8`. So the
curated hapN has no fixed draft hapN behind it.

**pretext-to-asm already handles it.** The external tool wrote one set of files
per tag into `pretext_to_asm/2026-11-26T15_07_41/`:

| hap  | `*.primary.curated.fa` | seqs | chr list rows | AGP objects |
|------|------------------------|------|---------------|-------------|
| hap1 | 3.47 GB | 1377 | 32 (`SUPER_1_HAP1` … `SUPER_B2_HAP1`) | 1377 |
| hap2 | 3.38 GB | 1278 | 31 | 1278 |
| hap3 | 3.17 GB | 30   | 30 | 30 |
| hap4 | 3.22 GB | 30   | 30 | 30 |

All unplaced scaffolds went to hap1/hap2. FASTA headers look like
`>SUPER_1_HAP3`. `daHomAlpi1.1.info.yaml` still reports only HAP1/HAP2 under
`assemblies:`, which is a limitation of the tool, not grit. grit's tracker recorded
only the `hap1_*`/`hap2_*` keys (`_OUTPUT_SPECS`), so it never saw hap3/hap4.

**Hi-C maps.** Only hap1 was remapped. grit ran three `hic_remapping/*_hap1`
runs (Oct 29, Nov 4, Nov 10). The Nov 10 run has `hap1_curated.pretext` +
`hr.pretext` but no `*normal.pretext`. The curator then ran curationpretext **by
hand** twice in the workdir root (`curationpretext_1_5_1_*.log`, outdir `.`,
`pretext_maps_processed/daHomAlpi1.hap1.curated_normal.pretext`, Nov 26 input).
grit does not track those runs. No hap2/3/4 map exists. This was probably memory
(3.5 GB haplotype); compare `--high-mem` in 2974f13. That is a guess and I did
not confirm it.

**finalize-qc (Dec 1, `finalize_qc/2026-12-01T15_35_25/finalize_qc.log`)**
- Copied hap1 and hap2 FASTA, touched empty hap1/hap2 haplotig files, and copied
  the hap1 chr list.
- `truncate -s 0` on the hap2 chr list (no hap2 map, so scaffold level).
- Published the **Nov 4** hap1 map (built from the Nov 2 assembly) to NFS. That
  map is stale, because the up-to-date maps were the untracked manual ones
  (a stale-map warning is tracked separately in `TODO/tiny.md`).
- Ran BUSCO on hap1 only and MerquryFK on `hap1.fa hap2.fa` only (the script
  handles at most two assemblies).

**What the curator did by hand (Dec 2, 10:00–10:01, curated dir
`assembly/curated/daHomAlpi1.1/`)**
- `cp` of `daHomAlpi1.hap{3,4}.1.primary.curated.fa`.
- Created empty `daHomAlpi1.hap{3,4}.1.all_haplotigs.curated.fa`.
- Created **empty** `daHomAlpi1.hap{3,4}.1.primary.chromosome.list.csv`
  (scaffold level, even though pretext-to-asm had produced 30-row lists).
- Re-copied `merquryk/` (identical contents, hap1/hap2 only).

End state in the curated dir: 4 FASTAs, 4 haplotig placeholders, 4 chr lists
(only hap1 non-empty). That matches the rule "a haplotype with a Hi-C map is
chromosome level, otherwise scaffold level". Jira "Chromosome list files" = 1
agrees.

**Downstream is already N-haplotype aware.** The *deployed*
`/software/grit/projects/vgp_submission/modules/GritJiraIssue.py`
(`get_haplotypes`, which `post_process_rc` uses through
`get_haplotype_specific_assembly_names`) returns `hap1..hapN` when YAML
`ploidy` is not haploid/diploid. N comes from the Jira field
`curated_haplotypes`. When that field is empty it calls
`exit("No value in curated_haplotypes JIRA field for polyploid assembly")`. A
haplotype counts as chromosome level when its curated `chromosome.list.csv` is
non-empty (`does_haplotype_have_chromosomes`). So `grit pp` on RC-4924 would
currently die in `post_process_rc` until someone sets `curated_haplotypes = 4`.

The copy at `~/gitlab/vgp_submission/modules` (my `gritjiraissue_path`) is an
older version without this ploidy branch. It hard-codes
`['hap1','hap2','maternal','paternal']`.

### Every place that assumes ≤ 2 haplotypes

Context / registry
- `grit/core/context.py`: `_detect_assembly_type` returns `(type, hap1_prefix,
  hap2_prefix)`, and `CurationContext.hap1_prefix`/`hap2_prefix` are the only
  haplotype fields. `from_ticket` does not read `ploidy` or `curated_haplotypes`.
- `grit/core/registry.py` (`register`, `_refresh_pending_jobs`) and
  `click_cli.py` `_state-update` store and pass only `hap1_prefix`/`hap2_prefix`
  into `collect_outputs`.

Output specs / step names (all keyed by literal step name)
- `grit/utils/helpers.py`: `collect_outputs` and `write_fake_outputs` format only
  `{hap1}`/`{hap2}`. `_get_step_specs` maps `hic_remapping_hap2` and
  `rename_and_orient_hap2` by exact name. `finished_run_outputs(hap1=, hap2=)`.
- `grit/core/manifests.py`: `STEP_MANIFESTS["hic_remapping_hap2"]`, plus the
  step-category map.
- `grit/core/cleanup.py`: `_STEPS_KEEP_LATEST` lists `hic_remapping_hap2` by name.
- `grit/steps/post_curation/pretext_to_asm.py`: `_OUTPUT_SPECS` has hap1/hap2
  keys only. Its "primary" fallback specs exclude only the `hap1`/`hap2` tokens,
  so a `hap3` file can match as `hap1_fa`/`hap1_haplotigs`/`hap1_chr_list` when
  hap1's own spec misses. Dry-run fakes hap1/hap2 only.

Canonical resolvers (`grit/utils/helpers.py`)
- `find_canonical_map`: `is_hap2 ? hic_remapping_hap2 : hic_remapping`.
  Every other prefix, including hap3, falls through to **hap1's** step and key,
  which is wrong-haplotype publishing.
- `find_canonical_haplotigs._combined`, `find_canonical_chr_list` no-prefix
  fallback, `find_curated_fa`, `find_hap_agp`,
  `finalize_qc._raise_if_yaml_pta_mismatch`: these filter "no-prefix" files by
  `"hap1" not in name and "hap2" not in name`, so a `hap3` file passes as
  unprefixed and can land on hap1.
- `_recurate_step_name`, `_rename_and_orient_step_name`: hap2 vs everything
  else. For hap3+ they return hap1's step, so hap1's recurate/rename-and-orient
  output would compete in hap3's canonical pool. That pool matches on
  `hap3_fa`, which those steps never write, so in practice nothing leaks. Still
  wrong by construction.
- `_refuse_missing_hap2`, `is_single_hap`, `refuse_hap2_on_single_hap`: fine
  as they are.

Steps
- `hic_remapping.py`: `run_hap1`/`run_hap2`, `_OUTPUT_SPECS_HAP2`,
  `_dry_run_hic_remapping_for_hap` (`step_name.endswith("_hap2")`), `--hap2`.
- `finalize_qc.py`: `haps_to_process = [hap1, hap2]`, `--hapN-*` overrides for
  1 and 2, `_hap2_has_map`, `_hap2_chromosome_level`, `--hap2-level`, map copy
  for hap1 + hap2.
- `post_processing.py`: `_refuse_hap2_chr_list_against_jira` (1 vs 2, hap2 file only).
- `qv.py` + `scripts/kmer_completeness.sh`: hap1/hap2 only (MerquryFK limit).
  Dry-run fake `.qv` rows are hap1/hap2.
- `setup.py`: concatenates the hap1 + hap2 decontaminated drafts only.
- `busco_curated.py`: hap1 only (by design).
- hap1/hap2-only and out of scope here: `rename_and_orient`,
  `pretext_to_asm_recurate`, `post_curation(_recurate)`, `blast_contaminants`,
  `microchromosome_*`, `super_to_scaffold`, `haplotig_files` (literal `hap2`).

Status / tutorial
- `grit/core/status.py` `_canonical_haps` returns `[hap1, hap2]`. `_canonical_mark`
  is already index-generic (`(1)`…`(N)`). The tips say "add --hap2".
- `grit/core/tutorial_lessons.py`: assembly-types screen (tutorial 0) and
  `--hap2` flag hints. No polyploid fixture.

## Design

Smallest change that makes RC-4924 work without manual steps. hap1/hap2
behaviour stays exactly as it is. Only `pretext_to_asm`, `hic-remapping`,
`finalize-qc`, `pp` and `status` learn about hap3+. Every other step stays
hap1/hap2 and says so.

### 1. Where N comes from: pretext-to-asm output, not the YAML

The YAML only has `hap1`/`hap2` even for a tetraploid, and the extra haplotypes
are created by painting tags during curation. So N can only be known after
pretext-to-asm. `_detect_assembly_type`, `hap1_prefix`, `hap2_prefix` and the
registry entry **stay unchanged**. Nothing in `CurationContext` changes, and
there is no compatibility question.

There is one guard (D7). `_detect_assembly_type` raises
`UnsupportedAssemblyTypeError` when the YAML has any `hap\d+` key beyond `hap2`.
That is the existing `ClickException` used for paternal/maternal. Without the
guard, `setup` would silently concatenate only hap1+hap2 into `original.fa`. The
message says such YAMLs aren't supported until the YAML format is updated.

New helper in `grit/utils/helpers.py`:

```python
def curated_haps(ctx) -> list[str]:
    """Haplotypes to publish: hap1_prefix (+hap2_prefix), plus hap3.. that pretext-to-asm wrote."""
```

- Single-hap returns `[hap1_prefix]`.
- Otherwise it returns `["hap1", "hap2"]` plus every `hapN` (N ≥ 3) whose
  `hapN_fa` key `collect_outputs()` finds in the latest settled `pretext_to_asm`
  run dir, using the `{hapN}` specs of §2 (the existing re-glob path, so it also
  covers old runs like RC-4924's whose records lack hap3). No separate glob
  fallback. Results are sorted numerically.
- Under `--print-only` with no pretext-to-asm run it returns hap1/hap2, as today.

A shared token regex `_HAP_TOKEN = re.compile(r"\.hap\d+\.")` replaces every
`"hap1" not in name and "hap2" not in name` check listed above. This fixes the
"hap3 file passes as unprefixed and lands on hap1" bug class in one place.

### 2. pretext-to-asm: record hapN outputs

`collect_outputs` gains one rule. A spec whose pattern contains `{hapN}` is
expanded for every `hap\d+` token (N ≥ 3) found in the run dir, giving key
`hap{N}_fa` etc. `pretext_to_asm._OUTPUT_SPECS` adds three such specs (fa,
haplotigs, chr list) beside the hap1/hap2 ones. Those three cover
`run_pretext_to_asm`, `_step_output`'s re-glob and `grit status` without
touching any call site. The `"primary"` fallback specs exclude `hap` by regex
rather than by the literal `hap1`/`hap2` tokens.

The canonical resolvers then work for `hap3` unchanged. The pool keys are
already `f"{hap_prefix}_fa"`, and only `pretext_to_asm` will ever offer
`hap3_fa`. `_recurate_step_name`/`_rename_and_orient_step_name` return `None`
for hap3+, and the pool drops `None`s. This is explicit rather than reusing
hap1's step.

No new AGP validation. pretext-to-asm already splits on `HAPn` tags.

### 3. hic-remapping: `--hap N` (repeatable)

Decision: **add it.** RC-4924 shows that a haplotype grit can't remap gets
remapped by hand, outside tracking. finalize-qc then publishes a stale map.
The rule "has a map → chromosome level" also needs grit to know about the
map. The per-haplotype code already exists (`_submit_hic_remapping(ctx,
hap_prefix, step_name)`), so this is mostly plumbing.

- `--hap N` (`multiple=True`, `IntRange(min=1)`) remaps exactly those haplotypes.
  Example: `--hap 3 --hap 4` does not imply hap1.
- `--hap2` is unioned with `--hap`: `set(hap) | ({1, 2} if hap2 else set())`,
  so `--hap2 --hap 3` remaps 1, 2 and 3. No `UsageError` for combining them.
- No flag means hap1 only, as today.
- No separate check that N is in `curated_haps(ctx)`: `find_canonical_fa`
  raises `FileNotFoundError` for an unknown haplotype before anything is
  recorded or submitted (the FASTA is resolved before `tracker.start()`).
- Step name `hic_step(n)` = `hic_remapping` for 1, `hic_remapping_hap{n}`
  otherwise, so `hic_remapping_hap2` keeps its name and existing records stay
  valid. Output keys are `hap{n}_pretext` / `hap{n}_normal_pretext`, from
  `_output_specs(n)`, which replaces `_OUTPUT_SPECS`/`_OUTPUT_SPECS_HAP2`. The
  run-dir suffix is already `hap_prefix`.
- Any lookup that today names `hic_remapping_hap2` matches `hic_remapping_hap\d+`
  instead: `_get_step_specs`, `STEP_MANIFESTS` (one regex lookup in
  `verify_outputs`), cleanup's `_STEPS_KEEP_LATEST`, `find_canonical_map`
  (step and key from the haplotype number), and the dry-run key derivation.
  That keeps the epilogue → `_state-update` → `finished_run_outputs` path and
  `_resolve_gone_job` working for hap3+.
- `run_hic_remapping(ctx, haps=[...])` replaces `run_hap1`/`run_hap2`. Callers
  are `post_curation` and `post_curation_recurate`, which keep `--hap2` only
  (decision D4).
- `--assembly` still applies to hap1 only.

### 4. finalize-qc: copy all, at most two at chromosome level

- `haps_to_process = curated_haps(ctx)`. For each haplotype: copy the FASTA, copy
  or touch the haplotig file, copy or truncate the chr list, and copy the map if
  there is one. The NFS name for hap3 is `{tol_id}.{v}.hap3.curated.pretext`.
  This is the existing loop body with the `{hap1, hap2}` override dicts
  defaulting to `None` for hap3+. A haplotype published at scaffold level still
  gets its map copied to NFS when it has one; only its chr list is emptied.
- **Level rule (D3, D5).** Jira "Chromosome list files" only holds 1 or 2, so
  **at most two haplotypes are published at chromosome level**. Every other
  haplotype is published at scaffold level (chr list `truncate -s 0`). The
  guess:
  - hap1 is chromosome level, unless `--hap-level 1=scaffold`.
  - Any other haplotype is a chromosome-level *candidate* iff
    `find_canonical_map` finds its map. `_hap2_has_map` becomes
    `_has_map(ctx, hap)`.
  - At most two chromosome-level haplotypes: use the guess. For a 2-haplotype
    ticket this is exactly today's behaviour.
  - More than two (hap1 plus two or more others with maps): grit does **not**
    pick. finalize-qc stops before copying anything, with a `UsageError` that
    lists the candidates and an example (`--hap-level 3=scaffold --hap-level
    4=scaffold`). The curator chooses. Picking "lowest-numbered" would silently
    demote a haplotype the curator remapped on purpose, and a wrong
    chromosome-level release can't be undone after pp. This applies in every
    mode, print-only and dry-run included.
  - Explicit `--hap-level` values are applied first and always win. If they
    leave more than two chromosome-level haplotypes, that is also a
    `UsageError`.
- `--hap2-level` becomes **`--hap-level N=chromosome|scaffold`**. It is
  repeatable and accepts any N, including 1. `--hap2-level X` stays as a hidden
  alias for `--hap-level 2=X` (it costs three lines).
- Confirmation: no table. The existing single `[y/N]` from
  `_hap2_chromosome_level` is generalised to "hapN has a map → confirm
  chromosome" (hap2 keeps today's prompt either way). N raises a `UsageError`
  pointing at `--hap-level`. Haplotypes set with `--hap-level` are not asked.
  With the two-chromosome cap there is at most one non-hap1 candidate to
  confirm. Non-tty, print-only and dry-run take the guess with a warning, as now.
- On a ticket with hap3+, finalize-qc ends with a tip: "QV and BUSCO cover
  hap1/hap2 only. Before `grit pp`, set Jira *Curated haplotypes* = N by hand:
  post_process_rc fails while it is empty."
- No `--hap3-assembly`-style overrides (YAGNI). `--curated-dir` plus `cp`
  covers the rare case.

### 5. pp cross-check

The accepted values stay as today: Jira "Chromosome list files" is 1 or 2
(D5). What changes is what gets counted, so a chromosome-level hap3 is not
missed. `_refuse_hap2_chr_list_against_jira` → `_refuse_chr_lists_against_jira`.
Let `n_chr` = the number of non-empty
`{tol_id}.{hap}.{v}.primary.chromosome.list.csv` over `curated_haps(ctx)`.
- One check: Jira set to 1 or 2 but different from `n_chr` (which also covers
  `n_chr > 2`): `UsageError` listing each haplotype's state and the fixes. The
  fixes are `truncate -s 0 …`, or `finalize-qc --hap-level N=chromosome`, or
  correcting the Jira field.

For a 2-haplotype ticket this is exactly today's check.

**Jira `curated_haplotypes`: grit neither reads nor writes it (D2).** For a
polyploid, `post_process_rc` exits with "No value in curated_haplotypes JIRA
field for polyploid assembly" while that field is empty. The exit comes from
the deployed GritJiraIssue `get_haplotypes`. The curator has to fill the field
in by hand before `grit pp`. finalize-qc's closing tip says so (§4), and the
CLAUDE.md update (§10) records it.

### 6. status

`_canonical_haps` → `curated_haps(ctx)`. The canonical-files table, the
`(1)`…`(N)` codes and the map download tips are already index-generic. The
existing `test_status` assertions only need a hap3 case. The tip text is
unchanged.

### 7. Dry-run

- `pretext_to_asm` dry-run: unchanged; no hapN faking from `HAPn` AGP tags
  (`write_fake_outputs` skips `{hapN}` specs). hapN paths are covered by unit tests.
- `hic-remapping --hap N` dry-run: the existing `_dry_run_hic_remapping_for_hap`
  with key/step from N.
- `finalize-qc` dry-run loops `curated_haps`.
- `qv` dry-run: unchanged.

`_DRY_RUN_SUPPORTED_COMMANDS` is unchanged.

### 8. Tutorial

Text only, no new scenario, fixture or lesson (D6). Tutorial 0's "assembly
types" screen gets one or two sentences. They say that pretext-to-asm can
produce many haplotypes (one per `HAPn` tag painted in PretextView) and that
grit copies them all into the curated dir at the end, in finalize-qc. No
`test_tutorial` changes beyond what already covers tutorial 0.

### 9. Tests

- `test_helpers_canonical.py`: `curated_haps` (tracked keys, re-globbed keys of
  an old run, single-hap). `find_canonical_{fa,chr_list,haplotigs}(ctx, "hap3")` resolve
  hap3's pretext-to-asm files. A hap3 file never resolves for hap1 when hap1's
  own file is missing (regression for the token filter).
  `find_canonical_map(ctx, "hap3")` reads only `hic_remapping_hap3`.
- `test_helpers.py`: `collect_outputs` `{hapN}` expansion.
- `test_post_curation.py`: hic-remapping `--hap 3 --hap 4` submits only those,
  with step names `hic_remapping_hap{3,4}`. `--hap2` + `--hap` is unioned.
  `--hap 5` on a 4-haplotype ticket raises `FileNotFoundError` without a
  stranded `started` record.
- `test_post_curation.py`: finalize-qc on a 4-haplotype layout (RC-4924's shape:
  hap1 map only) copies 4 FASTAs, gives hap1 a non-empty chr list and hap2–4
  empty ones, and publishes the hap1 map only. `--hap-level 3=chromosome` copies
  hap3's list. `--hap2-level` alias still works. `--hap-level 1=scaffold`
  empties hap1's list.
- finalize-qc two-chromosome cap: maps for hap2 and hap3 (three candidates)
  raise a `UsageError` before any copy, in every mode. `--hap-level 3=scaffold`
  resolves it. `--hap-level` values that leave three chromosome-level haplotypes
  raise.
- pp: 4 haplotypes with one non-empty list and Jira 1 pass. Jira 2 raises. Hap3
  non-empty with hap2 empty and Jira 2 passes (counted over all haplotypes).
  Three non-empty lists raise (same `n_chr != jira` check).
- `test_context.py`: a YAML with a `hap3:` key raises `UnsupportedAssemblyTypeError`.
- `test_bsub_submission.py` already enforces epilogue and failure handling for
  every `_submit_bsub` call site. No change needed.
- No `tests/local_smoke_test.sh` block.

### 10. CLAUDE.md sections to update

- "`--hap2` means hap1 *and* hap2": add `hic-remapping --hap N` and the
  `hic_remapping_hap{N}` step names.
- "hap2 assembly level is decided by finalize-qc": generalise it to every
  haplotype. Cover `--hap-level` (including `1=scaffold`), the `[y/N]` prompt,
  the at-most-two chromosome-level cap and its `UsageError`, and pp counting
  non-empty lists over all haplotypes against the 1/2 Jira field. Add the note
  that a polyploid's Jira `curated_haplotypes` must be filled by hand or
  post_process_rc fails; grit does not check it.
- "Canonical FASTA priority": `find_canonical_map` per-haplotype step
  `hic_remapping_hap{N}`; hap3+ resolve only from `pretext_to_asm`;
  `curated_haps()`.
- "Assembly type detection": hap3+ are not YAML keys. They come from painted
  `HAPn` AGP tags via pretext-to-asm, and the tag number is the published
  number. A YAML `hap3:` key raises.
- Tutorial 0 description (the multi-haplotype sentence).

## Decisions

Answered by the user on 2026-12-02. The Design above already reflects them.

- **D1. QV:** hap1/hap2 only for now (MerquryFK takes at most two assemblies).
  BUSCO stays hap1 only. May be revisited later.
- **D2. Jira `curated_haplotypes`:** grit neither writes nor checks it for now.
  post_process_rc fails while the field is empty, so the curator fills it in by
  hand (§5, tip in §4).
- **D3. hap1 level:** chromosome level by default. `--hap-level 1=scaffold` is
  allowed as the rare override.
- **D4. `post-curation --hap N`:** no. post-curation and post-curation-recurate
  keep `--hap2` only. Extra haplotypes are remapped with `hic-remapping --hap N`.
- **D5. "Chromosome list files" accepts only 1 or 2.** At most two haplotypes
  are published at chromosome level, and all others at scaffold level. With more
  than two candidates, finalize-qc makes the curator choose via `--hap-level`
  (§4). The pp check keeps the 1/2 values and counts non-empty chr lists over
  every haplotype (§5).
- **D6. Tutorial:** text only, in tutorial 0 (§8).
- **D7. Real `hap3:`/`hap4:` YAML keys:** they are refused at context build
  (`UnsupportedAssemblyTypeError`, the existing paternal/maternal error) until
  the YAML format is updated (§1). They may be supported later.
- **D8. Other steps** (rename-and-orient, recurate, blast-contaminants,
  microchromosome, super-to-scaffold, haplotig-files) are usually not needed for
  hap3+. They stay out of scope and keep working on hap1/hap2. hap3+ canonical
  files come only from pretext-to-asm.
- **D9. Haplotype numbering:** the painted `HAPn` tag is always the published
  haplotype number. grit takes the number from pretext-to-asm's file names and
  never renumbers.

Related work tracked elsewhere: finalize-qc publishing a map older than its
haplotype's canonical FASTA (seen on RC-4924) is in `TODO/tiny.md`. The
`gritjiraissue_path` copies that differ in polyploid support are covered by
`TODO/64_tolaprod_jira.md`.

## Implementation notes

Implemented on `feat/multi-haplotype` with the simplifications above. Small
behaviour changes beyond the design:

- `hic-remapping` resolves the input FASTA before `tracker.start()`, so a failed
  lookup (any haplotype) no longer strands a `started` record.
- finalize-qc copies non-hap1 maps only for `curated_haps(ctx)[1:]`, so a
  single-hap ticket no longer tries to copy a hap2 map.
- pp's check is skipped while any curated haplotype's chr list is missing
  (as it was for a missing hap2 list), and now also counts hap1's list.
